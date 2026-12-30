"""Validate text before embedding or storing it. Each operation uses one transaction."""

import hashlib
import json
import re
from datetime import date, datetime
from functools import lru_cache
from typing import Literal
from uuid import UUID
from zoneinfo import ZoneInfo

import numpy as np
import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, FiniteFloat

from city_ops.config import get_settings
from city_ops.security.sanitizer import checked, safe_text


@lru_cache(maxsize=2)
def _embed_model(name, cache):
    from fastembed import TextEmbedding

    return TextEmbedding(model_name=name, cache_dir=str(cache))


def vector(text, provider, settings, *, query=False):
    if provider == "hash_fallback":
        values = np.zeros(384)
        for word in re.findall(r"[^\W_]+", text.casefold()) or [text]:
            digest = hashlib.blake2b(word.encode(), digest_size=8).digest()
            values[int.from_bytes(digest, "little") % 384] += 1
    elif provider == "fastembed":
        model = _embed_model(
            settings.embedding_model, settings.resolve_path(settings.fastembed_cache_path)
        )
        values = next(model.query_embed(text) if query else model.passage_embed([text]))
    else:
        raise ValueError("Unknown embedding provider.")
    norm = np.linalg.norm(values)
    if len(values) != 384 or not np.isfinite(norm) or not norm:
        raise ValueError("A valid 384-dimensional embedding is required.")
    return (values / norm).tolist()

Status = Literal["open", "monitoring", "escalated", "resolved", "false_positive"]
Severity = Literal["low", "medium", "high", "critical"]
TABLES = ("entities", "facts", "incidents")
TRANSITIONS = {
    "open": {"monitoring", "escalated", "resolved", "false_positive"},
    "monitoring": {"escalated", "resolved", "false_positive"},
    "escalated": {"monitoring", "resolved", "false_positive"},
    "resolved": set(),
    "false_positive": set(),
}


class Incident(BaseModel):
    model_config = ConfigDict(extra="forbid")
    incident_key: str
    title: str
    summary: str
    entity_name: str
    dataset: str = "ridership_headline"
    metric_name: str = "ridership"
    severity: Severity = "medium"
    status: Status = "open"
    baseline_value: FiniteFloat | None = None
    observed_value: FiniteFloat | None = None
    deviation_pct: FiniteFloat | None = None
    window_start: date | None = None
    window_end: date | None = None
    evidence: dict = Field(default_factory=dict)
    note: str = ""
    session_id: str = ""


class MemoryStore:
    def __init__(self, dsn=None, provider=None):
        self.settings = get_settings()
        self.dsn = dsn or self.settings.effective_database_url
        self.provider = provider or self.settings.embedding_provider

    def _conn(self):
        return psycopg.connect(self.dsn, row_factory=dict_row, connect_timeout=5)

    def _embed(self, text, query=False):
        return json.dumps(vector(text, self.provider, self.settings, query=query))

    def get(self, kind: str, record_id: UUID):
        """Fetch a record by ID without internal indexes or embeddings."""
        if kind not in TABLES:
            raise ValueError("Unknown memory type.")
        with self._conn() as conn:
            row = conn.execute(
                f"SELECT to_jsonb(t)-'embedding'-'search_tsv' AS data "
                f"FROM memory_{kind} t WHERE id=%s",
                (UUID(str(record_id)),),
            ).fetchone()
            return row["data"] if row else None

    def delete_one(self, kind: str, record_id: UUID):
        """Local only. Deleting an incident also deletes its audit history."""
        if kind not in TABLES:
            raise ValueError("Unknown memory type.")
        with self._conn() as conn:
            result = conn.execute(
                f"DELETE FROM memory_{kind} WHERE id=%s", (UUID(str(record_id)),)
            )
            return result.rowcount == 1

    def upsert(self, record_type, key_or_name, content_or_type, attributes=None, source_dataset=""):
        name = safe_text(key_or_name, 200)
        content = safe_text(content_or_type, 100 if record_type == "entity" else 2000)
        source = safe_text(source_dataset, 160, optional=True)
        attrs = checked(attributes or {})
        if record_type == "entity":
            desc = safe_text(attrs.get("description", ""), optional=True)
            query = """INSERT INTO memory_entities AS e
                (canonical_name,entity_type,attributes,source_dataset,embedding,description)
                VALUES (%s,%s,%s,%s,%s::vector,%s)
                ON CONFLICT (entity_type,canonical_name) DO UPDATE SET
                attributes=excluded.attributes, description=excluded.description,
                source_dataset=excluded.source_dataset,embedding=excluded.embedding,
                seen_count=e.seen_count+1,last_seen_at=now(),updated_at=now()
                RETURNING id,canonical_name,seen_count"""
            extra = (desc,)
        elif record_type == "fact":
            query = """INSERT INTO memory_facts AS f
                (fact_key,content,metadata,source_dataset,embedding)
                VALUES (%s,%s,%s,%s,%s::vector)
                ON CONFLICT (fact_key) DO UPDATE SET
                version=f.version+((f.content,f.metadata,f.source_dataset) IS DISTINCT FROM
                (excluded.content,excluded.metadata,excluded.source_dataset))::int,
                content=excluded.content,metadata=excluded.metadata,
                source_dataset=excluded.source_dataset,embedding=excluded.embedding,updated_at=now()
                RETURNING id,fact_key,version"""
            extra = ()
        else:
            raise ValueError("Unknown memory type.")
        emb = self._embed(" ".join((name, content, *extra)))
        with self._conn() as conn:
            return conn.execute(
                query, (name, content, Jsonb(attrs), source, emb, *extra)
            ).fetchone()

    def record(self, **values):
        event = Incident(**values)
        if event.window_start and event.window_end and event.window_start > event.window_end:
            raise ValueError("Invalid incident date range.")
        data = event.model_dump()
        note = safe_text(data.pop("note"), 500, optional=True)
        session = safe_text(data.pop("session_id"), 120, optional=True)
        for key, value in data.items():
            if isinstance(value, str):
                data[key] = safe_text(value, 2000 if key == "summary" else 200)
            elif isinstance(value, date):
                data[key] = datetime.combine(
                    value, datetime.min.time(), ZoneInfo("Asia/Kuala_Lumpur")
                )
        data["evidence"] = Jsonb(checked(data["evidence"]))
        data["embedding"] = self._embed(
            " ".join(data[k] for k in ("entity_name", "title", "summary"))
        )
        with self._conn() as conn:
            # Serialize inserts per entity to avoid concurrent semantic duplicates.
            conn.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (data["entity_name"],)
            )
            old = conn.execute(
                "SELECT * FROM memory_incidents WHERE incident_key=%s FOR UPDATE",
                (data["incident_key"],),
            ).fetchone()
            if old and old["entity_name"] != data["entity_name"]:
                raise ValueError("Incident key belongs to another entity.")
            if not old:
                old = conn.execute(
                    """SELECT * FROM memory_incidents
                    WHERE entity_name=%s AND status NOT IN ('resolved','false_positive')
                    AND 1-(embedding <=> %s::vector) >= %s
                    ORDER BY embedding <=> %s::vector LIMIT 1 FOR UPDATE""",
                    (
                        data["entity_name"],
                        data["embedding"],
                        self.settings.memory_dedup_similarity_threshold,
                        data["embedding"],
                    ),
                ).fetchone()
            action = self._action(old, data)
            current = self._save(conn, old, data, action)
            self._audit(conn, old or {}, current, action, note, session)
            return {
                "action": action,
                "incident_id": current["id"],
                **{
                    k: current[k] for k in ("incident_key", "version", "status", "occurrence_count")
                },
            }

    @staticmethod
    def _action(old, data):
        if not old:
            if data["status"] != "open":
                raise ValueError("New incidents must start with status open.")
            return "created"
        if old["status"] != data["status"]:
            if data["status"] not in TRANSITIONS[old["status"]]:
                raise ValueError("Invalid incident transition.")
            return "resolved" if data["status"] == "resolved" else "status_changed"
        fields = (
            "severity",
            "baseline_value",
            "observed_value",
            "deviation_pct",
            "window_start",
            "window_end",
            "metric_name",
            "dataset",
        )
        return "updated" if any(old[k] != data[k] for k in fields) else "deduplicated"

    @staticmethod
    def _save(conn, old, data, action):
        if not old:
            query = """INSERT INTO memory_incidents
            (incident_key,title,summary,entity_name,dataset,metric_name,severity,status,
             baseline_value,observed_value,deviation_pct,window_start,window_end,evidence,embedding)
            VALUES (%(incident_key)s,%(title)s,%(summary)s,%(entity_name)s,%(dataset)s,
            %(metric_name)s,%(severity)s,%(status)s,%(baseline_value)s,%(observed_value)s,
            %(deviation_pct)s,%(window_start)s,%(window_end)s,%(evidence)s,%(embedding)s::vector)
            RETURNING *"""
        else:
            data["id"] = old["id"]
            changes = (
                ""
                if action == "deduplicated"
                else """
                title=%(title)s,summary=%(summary)s,dataset=%(dataset)s,metric_name=%(metric_name)s,
                severity=%(severity)s,status=%(status)s,baseline_value=%(baseline_value)s,
                observed_value=%(observed_value)s,deviation_pct=%(deviation_pct)s,
                window_start=%(window_start)s,window_end=%(window_end)s,evidence=%(evidence)s,
                embedding=%(embedding)s::vector,version=version+1,updated_at=clock_timestamp(),"""
            )
            query = f"""UPDATE memory_incidents SET {changes}
                occurrence_count=occurrence_count+1,last_seen_at=clock_timestamp()
                WHERE id=%(id)s RETURNING *"""
        return conn.execute(query, data).fetchone()

    @staticmethod
    def _audit(conn, old, new, action, note, session):
        def snapshot(row):
            return {k: v for k, v in row.items() if k not in ("embedding", "search_tsv")}

        payload = {"before": snapshot(old), "after": snapshot(new)}
        conn.execute(
            """INSERT INTO memory_incident_history
            (incident_id,version,change_type,previous_status,new_status,previous_severity,
             new_severity,previous_observed_value,new_observed_value,note,session_id,
             evidence_snapshot) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            (
                new["id"],
                new["version"],
                action,
                old.get("status"),
                new["status"],
                old.get("severity"),
                new["severity"],
                old.get("observed_value"),
                new["observed_value"],
                note,
                session,
                Jsonb(payload, dumps=lambda obj: json.dumps(obj, default=str)),
            ),
        )

    def history(self, incident_id):
        with self._conn() as conn:
            return conn.execute(
                """SELECT * FROM memory_incident_history
                WHERE incident_id=%s ORDER BY id""",
                (incident_id,),
            ).fetchall()

    def search(self, query, memory_types=None, status=None, top_k=5):
        text = safe_text(query, 500)
        types = memory_types if memory_types is not None else TABLES
        if (
            not set(types) <= set(TABLES)
            or not 1 <= top_k <= 50
            or (status is not None and status not in TRANSITIONS)
        ):
            raise ValueError("Invalid search filters.")
        params = {"text": text, "v": self._embed(text, True), "limit": top_k, "status": status}
        results = {}
        with self._conn() as conn:
            for branch in ("vector", "fts"):
                candidates = []
                for kind in TABLES:
                    if kind not in types or (status and kind != "incidents"):
                        continue
                    # Rank candidates globally across the allowed tables.
                    where = "status=%(status)s AND " if status else ""
                    if branch == "vector":
                        order = "embedding <=> %(v)s::vector"
                        condition = "embedding IS NOT NULL"
                        score = f"1-({order})"
                    else:
                        ts = "plainto_tsquery('english',%(text)s)"
                        condition = f"search_tsv @@ {ts}"
                        score = f"ts_rank_cd(search_tsv,{ts})"
                        order = score + " DESC"
                    sql = f"""SELECT to_jsonb(t)-'embedding'-'search_tsv' AS record,
                        {score} AS score FROM memory_{kind} t WHERE {where}{condition}
                        ORDER BY {order} LIMIT %(limit)s"""
                    for row in conn.execute(sql, params):
                        candidates.append((row["score"], kind, row["record"]))
                candidates.sort(key=lambda v: (-v[0], v[2]["id"]))
                for rank, (score, kind, row) in enumerate(candidates[:top_k], 1):
                    hit = results.setdefault(
                        (kind, row["id"]),
                        dict(row, memory_type=kind, rrf_score=0.0, vector_score=0.0, fts_score=0.0),
                    )
                    hit[branch + "_score"] = score
                    hit["rrf_score"] += 1 / (self.settings.memory_rrf_k + rank)
            hits = sorted(results.values(), key=lambda item: -item["rrf_score"])[:top_k]
            for hit in hits:
                if hit["memory_type"] == "incidents":
                    hit["history"] = conn.execute(
                        """SELECT version,change_type,new_status,
                        new_observed_value,session_id,recorded_at FROM memory_incident_history
                        WHERE incident_id=%s ORDER BY id DESC LIMIT 5""",
                        (hit["id"],),
                    ).fetchall()
            return hits
