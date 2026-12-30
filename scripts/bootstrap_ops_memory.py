"""从真实清洗后的 data.gov.my 公开数据计算并幂等建档初始运营基线记忆。

用途：
- 解决全新部署时持久化记忆库为空、操作员无法立即体验混合检索的问题；
- 所有数字、实体、基线与异常事件均由 analytics 模块实时从清洗后 Parquet 计算得出，绝无硬编码假数据；
- 默认仅在数据库为空时执行（幂等安全），传入 --force 可显式重算补充。
"""

from __future__ import annotations

import argparse
import json
import re

import psycopg

from city_ops.config import get_settings
from city_ops.data import analytics
from city_ops.data.pipeline import HEADLINE, OD
from city_ops.memory.store import MemoryStore

CORE_MODES = {
    "rail_komuter": ("KTM Komuter", "rail"),
    "rail_mrt_kajang": ("MRT Kajang", "rail"),
    "rail_lrt_kj": ("LRT Kelana Jaya", "rail"),
    "bus_rkl": ("Rapid KL Bus", "bus"),
}


def bootstrap(*, force: bool = False, store: MemoryStore | None = None) -> dict[str, object]:
    cfg = get_settings()
    root = cfg.resolve_path(cfg.data_processed_dir)
    mem = store or MemoryStore()

    if not force:
        with psycopg.connect(mem.dsn) as conn:
            existing = conn.execute("SELECT count(*) FROM memory_incidents").fetchone()[0]
        if existing > 0:
            return {"skipped": True, "reason": f"memory_incidents already has {existing} record(s)"}

    report = json.loads((root / "data_quality_report.json").read_text(encoding="utf-8"))
    hl_meta = report[HEADLINE]
    od_meta = report[OD]
    end = min(hl_meta["end_date"], od_meta["end_date"])
    start = max(hl_meta["start_date"], od_meta["start_date"])

    # 1. 从真实 OD 汇总最活跃的 Top 4 站点写入 Entities
    od_summary = analytics.drilldown(root, end, end, None, 4)
    entities_written = 0
    for st in od_summary["stations"]:
        mem.upsert(
            "entity",
            st["station"],
            "station",
            attributes={"latest_observed_date": end, "daily_trips": st["ridership"]},
            source_dataset=OD,
        )
        entities_written += 1

    # 2. 从真实大盘计算核心线路 28 天基线并写入 Entities + Facts
    hl_df = analytics.headline(root, list(CORE_MODES))
    means, _ = analytics.baselines(hl_df, 28)
    latest_ts = analytics.bounds(end, end)[0]
    facts_written = 0
    for mode, (display, kind) in CORE_MODES.items():
        base_val = analytics.number(means.at[latest_ts, mode]) if latest_ts in means.index else None
        obs_val = analytics.number(hl_df.at[latest_ts, mode]) if latest_ts in hl_df.index else None
        mem.upsert(
            "entity",
            display,
            kind,
            attributes={"mode_column": mode, "reference_date": end, "baseline_28d": base_val},
            source_dataset=HEADLINE,
        )
        entities_written += 1
        if base_val is not None:
            mem.upsert(
                "fact",
                f"baseline:{mode}:latest",
                (
                    f"{display} 28-day comparable-day baseline on {end} was {base_val:,.1f} trips "
                    f"(observed {obs_val:,.0f} trips)."
                ),
                attributes={"mode": mode, "date": end, "baseline_value": base_val},
                source_dataset=HEADLINE,
            )
            facts_written += 1

    # 3. 从真实重叠窗口检出 KTM Komuter 最显著的 3 条异常并写入 Incidents
    detected = analytics.anomalies(root, start, end, 28, 2.0, -15.0, ["rail_komuter"])["anomalies"]
    top_hits = sorted(detected, key=lambda x: abs(x["deviation_pct"] or 0), reverse=True)[:3]
    incidents_written = 0
    for hit in top_hits:
        direction = "drop" if (hit["deviation_pct"] or 0) < 0 else "surge"
        mem.record(
            incident_key=f"bootstrap:{hit['incident_key']}",
            title=f"KTM Komuter {direction} on {hit['date']}",
            summary=(
                f"Observed {hit['observed_value']:,} trips vs 28-day baseline "
                f"{hit['baseline_value']:,.1f} ({hit['deviation_pct']:+.2f}%)."
            ),
            entity_name="KTM Komuter",
            dataset=HEADLINE,
            metric_name="rail_komuter",
            severity=hit["severity"],
            status="open",
            baseline_value=hit["baseline_value"],
            observed_value=hit["observed_value"],
            deviation_pct=hit["deviation_pct"],
            window_start=hit["date"],
            window_end=hit["date"],
            session_id="bootstrap-scan",
        )
        incidents_written += 1

    return {
        "skipped": False,
        "window": f"{start}..{end}",
        "entities_written": entities_written,
        "facts_written": facts_written,
        "incidents_written": incidents_written,
    }


FIELDS = {
    "entities": ("canonical_name", "entity_type", "description"),
    "facts": ("fact_key", "content"),
    "incidents": ("incident_key", "entity_name", "title", "summary"),
}
DEMO_TAG = re.compile(r"(?:^|[\s:])demo(?:[a-f0-9]{12}|[0-9]+|[-_][\w-]+)?(?=$|[\s:])", re.I)


def reindex(*, purge_demo: bool = False, store: MemoryStore | None = None) -> dict[str, object]:
    """Rebuild all 384d memory vectors in one transaction without changing business versions."""
    mem = store or MemoryStore()
    counts = {}
    with mem._conn() as conn:
        conn.execute("SET LOCAL lock_timeout = '30s'")
        conn.execute(
            "LOCK TABLE memory_entities, memory_facts, memory_incidents "
            "IN SHARE ROW EXCLUSIVE MODE"
        )
        for table, fields in FIELDS.items():
            changed = deleted = processed = 0
            with conn.cursor(name="reindex_" + table) as cursor:
                cursor.execute(f"SELECT id,{','.join(fields)} FROM memory_{table}")
                for row in cursor:
                    if purge_demo and DEMO_TAG.search(row[fields[0]]):
                        deleted += conn.execute(
                            f"DELETE FROM memory_{table} WHERE id=%s", (row["id"],)
                        ).rowcount
                        continue
                    values = fields[1:] if table == "incidents" else fields
                    vec = mem._embed(" ".join(row[f] for f in values))
                    changed += conn.execute(
                        f"UPDATE memory_{table} SET embedding=%s::vector "
                        "WHERE id=%s AND embedding IS DISTINCT FROM %s::vector",
                        (vec, row["id"], vec),
                    ).rowcount
                    processed += 1
            counts[table] = dict(processed=processed, updated=changed, purged=deleted)
    return {"provider": mem.provider, "tables": counts}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--force", action="store_true", help="即使已有记录也执行幂等建档")
    parser.add_argument("--reindex", action="store_true", help="重建全部运营记忆向量")
    parser.add_argument(
        "--purge-demo", action="store_true", help="清理 demo 标签记录（配合 --reindex）"
    )
    args = parser.parse_args()
    out = reindex(purge_demo=args.purge_demo) if args.reindex else bootstrap(force=args.force)
    print(json.dumps(out, indent=2))
