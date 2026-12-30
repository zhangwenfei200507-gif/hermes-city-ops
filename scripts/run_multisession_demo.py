"""Restart application containers between independent Hermes client sessions."""

import argparse
import json
import subprocess
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from uuid import uuid4

MODE = "rail_komuter"
ROOT = Path(__file__).resolve().parents[1]


def choose(items, last):
    drops = [
        x
        for x in items
        if x["date"] < last
        and (x["deviation_pct"] or 0) <= -15
        and date.fromisoformat(x["date"]).weekday() in (0, 1, 2, 3, 5)
    ]
    if not drops:
        raise ValueError("No comparable next day. Extend the OD date range.")
    return min(drops, key=lambda x: x["deviation_pct"])


def followup(value, baseline, previous):
    pct = round((value / baseline - 1) * 100, 4)
    if pct < previous:
        return "escalated", pct
    if abs(pct) < 15:
        return "resolved", pct
    return "monitoring", pct


def emit(**record):
    print(
        json.dumps({"at": datetime.now(UTC).isoformat(), **record}, ensure_ascii=False), flush=True
    )


def require(test, message):
    if not test:
        raise RuntimeError(message)


def registered_name(name):
    from tools.mcp.schema import mcp_prefixed_tool_name

    return mcp_prefixed_tool_name("city_ops", name)


def invoke(name, **args):
    from tools.registry import registry

    raw = registry.dispatch(registered_name(name), args)
    data = json.loads(raw) if isinstance(raw, str) else raw
    require("error" not in data, f"Hermes call failed for {name}.")
    payload = data.get("structuredContent", data.get("result", data))
    result = json.loads(payload) if isinstance(payload, str) else payload
    # 只归档本次演示自己的记忆，屏蔽无关检索候选。
    if name == "search_ops_memory":
        token = args["query"]
        result = {
            "results": [
                r
                for r in result["results"]
                if token
                in (r.get("entity_name") or r.get("canonical_name") or r.get("fact_key", ""))
            ]
        }
    emit(tool=name, arguments=args, result=result)
    return result


def first(token):
    read = invoke("read_resource", uri="cityops://schema/datasets")["datasets"]
    invoke("read_resource", uri="cityops://schema/memory")
    od, headline = read["ridership_od_komuter"], read["ridership_headline"]
    start = max(od["start_date"], headline["start_date"])
    last = min(od["end_date"], headline["end_date"])
    hits = invoke("detect_ridership_anomalies", window_start=start, window_end=last, modes=[MODE])
    hit = choose(hits["anomalies"], last)
    day = hit["date"]
    invoke("get_ridership_summary", start_date=day, end_date=day)
    invoke("detect_ridership_anomalies", window_start=day, window_end=day)
    detail = invoke("drilldown_komuter_od", start_date=day, end_date=day, top_k=3)
    require(detail["total"] > 0, "No OD data for this date.")
    route = detail["corridors"][0]
    entity = "Komuter " + token
    invoke(
        "upsert_fact_or_entity",
        record_type="entity",
        key_or_name=entity,
        content_or_type="rail",
        attributes={"top_corridor": route},
        source_dataset="ridership_od_komuter",
    )
    invoke(
        "upsert_fact_or_entity",
        record_type="fact",
        key_or_name="baseline " + token,
        content_or_type=f"Komuter {day} 28-day reference {hit['baseline_value']}",
        source_dataset="ridership_headline",
    )
    event = dict(
        incident_key=hit["incident_key"] + ":" + token,
        title="Komuter ridership drop",
        summary=f"Komuter {day} below reference",
        entity_name=entity,
        severity=hit["severity"],
        observed_value=hit["observed_value"],
        baseline_value=hit["baseline_value"],
        deviation_pct=hit["deviation_pct"],
        window_start=day,
        window_end=day,
        status="open",
        evidence={"corridor": route},
        session_id=token + "-1",
    )
    created = invoke("record_or_update_incident", **event)
    require(created["action"] == "created", "Expected a new incident.")
    again = invoke("detect_ridership_anomalies", window_start=day, window_end=day, modes=[MODE])
    require(again["anomalies"] == [hit], "Repeated scans disagree.")
    duplicate = invoke("record_or_update_incident", **event)
    require(
        duplicate["action"] == "deduplicated"
        and duplicate["occurrence_count"] == 2
        and duplicate["incident_id"] == created["incident_id"],
        "Deduplication failed.",
    )
    emit(
        brief=f"## Briefing #1 · {day}\n\n"
        f"KTM Komuter recorded {hit['observed_value']:,} trips against a 28-day baseline "
        f"of {hit['baseline_value']:,.1f} ({hit['deviation_pct']:+.2f}%). "
        f"The busiest corridor was {route['origin']} → {route['destination']} "
        f"with {route['ridership']:,} trips. Peak hour began at "
        f"{detail['peak_hours'][0]['time']}. Check timetables and holiday schedules.\n\n"
        f"Incident `{created['incident_id']}` remains open at v1 after two observations."
    )


def recall(token, kind, status=None):
    result = invoke("search_ops_memory", query=token, memory_types=[kind], status=status, top_k=10)
    require(len(result["results"]) == 1, f"Failed to recall {kind}.")
    return result["results"][0]


def second(token):
    old = recall(token, "incidents", "open")
    recall(token, "facts")
    recall(token, "entities")
    require(old["occurrence_count"] == 2 and old["version"] == 1, "Post-restart snapshot mismatch.")
    # 数据库可能按 UTC 返回时间。将时间转换到马来西亚本地日历。
    from datetime import timezone

    stamp = datetime.fromisoformat(old["window_end"]).astimezone(timezone(timedelta(hours=8)))
    day = (stamp.date() + timedelta(days=1)).isoformat()
    current = invoke("get_ridership_summary", start_date=day, end_date=day, modes=[MODE])
    scan = invoke("detect_ridership_anomalies", window_start=day, window_end=day, modes=[MODE])
    value = current["total"]
    status, pct = followup(value, old["baseline_value"], old["deviation_pct"])
    if scan["anomalies"] and status == "resolved":
        status = "monitoring"
    updated = invoke(
        "record_or_update_incident",
        incident_key=old["incident_key"],
        title=old["title"],
        summary=f"Komuter {day} {status}",
        entity_name=old["entity_name"],
        status=status,
        severity="low" if status == "resolved" else old["severity"],
        observed_value=value,
        baseline_value=old["baseline_value"],
        deviation_pct=pct,
        window_start=day,
        window_end=day,
        session_id=token + "-2",
        evidence={"new_alerts": scan["anomalies"]},
    )
    after = recall(token, "incidents", status)
    chain = [h["change_type"] for h in reversed(after["history"])]
    require(
        updated["incident_id"] == old["id"]
        and updated["version"] == 2
        and chain == ["created", "deduplicated", updated["action"]],
        "Audit trail mismatch.",
    )
    emit(
        brief=f"## Briefing #2 · {day}\n\n"
        "The open incident, baseline and line were recalled after restart. "
        f"Trips changed from {old['observed_value']:,.0f} to {value:,}. "
        f"Deviation moved from {old['deviation_pct']:+.2f}% to {pct:+.2f}%. "
        f"The next scan returned {len(scan['anomalies'])} alerts.\n\n"
        f"Incident `{old['id']}` moved from open to {status} at v2. "
        f"Audit trail · {' → '.join(chain)}."
    )


def client(phase, token, mode="live-llm"):
    from tools.mcp.manager import discover_mcp_tools
    from tools.mcp.runtime import shutdown_mcp_servers

    try:
        names = discover_mcp_tools(allowed_mcp_names=["city_ops"])
        emit(session=phase, run=token, hermes_tools=names)
        require(registered_name("search_ops_memory") in names, "MCP service unavailable.")
        if mode == "live-llm":
            from hermes_live import live_session

            live_session(phase, token, emit)
        else:
            (first if phase == 1 else second)(token)
    finally:
        shutdown_mcp_servers()


def compose(*args):
    return subprocess.run(
        ["docker", "compose", "--profile", "full", *args],
        cwd=ROOT,
        check=True,
        capture_output=True,
        encoding="utf8",
        timeout=600,
    ).stdout


def audit(token):
    """通过运行标签查持久化证据，避免将模型的自述误认为数据库操作。"""
    from city_ops.memory.store import MemoryStore

    store = MemoryStore()
    with store._conn() as conn:
        rows = conn.execute(
            """SELECT id, status, version, occurrence_count, incident_key, observed_value
            FROM memory_incidents WHERE strpos(incident_key,%s)>0""", (token,)
        ).fetchall()
        require(len(rows) == 1, "Expected exactly one tagged incident")
        row = rows[0]
        counts = conn.execute(
            """SELECT
                (SELECT count(*) FROM memory_entities WHERE strpos(canonical_name,%s)>0)
                    AS entities,
                (SELECT count(*) FROM memory_facts WHERE strpos(fact_key,%s)>0) AS facts""",
            (token, token),
        ).fetchone()
    history = store.history(row["id"])
    require(counts["entities"] and counts["facts"], "Missing baseline or entity")
    return dict(**row, **counts, history=[
        {k: h[k] for k in ("change_type", "version", "session_id", "new_status",
                           "new_observed_value", "recorded_at")} for h in history
    ])


def report(token, mode, records, briefs):
    restart = next(r for r in records if "restart_before" in r)
    turns = [r for r in records if "final_response" in r]
    model = turns[0]["model"] if turns else "Deterministic MCP client"
    lines = [
        "# Malaysia transit operations | Shift handover", "",
        f"Run `{token}` · {mode} · {model}", "",
        "| Session | Turn | Model | Input tokens | Output tokens | Elapsed |",
        "| --- | --- | --- | ---: | ---: | ---: |",
    ]
    for turn in turns:
        lines.append(
            f"| {turn['session']} | {turn['turn']} | {turn['model']} | "
            f"{turn['input_tokens']} | {turn['output_tokens']} | {turn['elapsed_s']}s |"
        )
    if not turns:
        lines.append("| Both | Scripted | No model | 0 | 0 | — |")
    lines.extend(["", briefs[0], "", "## Container hard restart", "",
                  "| Service | Started before (UTC) | Started after (UTC) |",
                  "| --- | --- | --- |"])
    for name, before in restart["restart_before"].items():
        lines.append(f"| {name} | {before} | {restart['restart_after'][name]} |")
    lines.extend(["", briefs[1], ""])
    evidence = next((r["audit"] for r in reversed(records) if "audit" in r), None)
    if evidence:
        lines.extend(["## Persistent evidence", ""])
        chain = " → ".join(h["change_type"] for h in evidence["history"])
        lines.append(f"Incident `{evidence['id']}` · {chain} · {evidence['status']}")
    lines.extend(["", "Source · Prasarana Malaysia and KTMB via data.gov.my, CC BY 4.0.", ""])
    return "\n".join(lines)


def demo(mode="live-llm"):
    token = "demo" + uuid4().hex[:12]
    records = []
    briefs = []
    services = ["mcp-server", "hermes-agent"]
    for phase in (1, 2):
        if phase == 2:

            def started():
                return {
                    s: subprocess.check_output(
                        [
                            "docker",
                            "inspect",
                            "--format",
                            "{{.State.StartedAt}}",
                            compose("ps", "-q", s).strip(),
                        ],
                        text=True,
                    ).strip()
                    for s in services
                }

            before = started()
            compose("restart", *services)
            compose("up", "--wait", "--no-recreate", "--no-build", *services)
            after = started()
            require(all(before[s] != after[s] for s in services), "Restart failed.")
            records.append(dict(at=datetime.now(UTC).isoformat(), mode=mode, run=token,
                                restart_before=before, restart_after=after))
        output = compose(
            "exec",
            "-T",
            "hermes-agent",
            "python",
            "/app/scripts/run_multisession_demo.py",
            "--mode", mode,
            "--session",
            str(phase),
            "--token",
            token,
        )
        for line in output.splitlines():
            if line.startswith('{"at":'):
                row = json.loads(line)
                row.update(mode=mode, session=phase, run=token)
                records.append(row)
                if "brief" in row:
                    briefs.append(row["brief"])
                    print(row["brief"])
        require(len(briefs) == phase, "Missing briefing.")
        if mode == "live-llm":
            snapshot = json.loads(compose(
                "exec", "-T", "mcp-server", "python", "/app/scripts/run_multisession_demo.py",
                "--audit", "--token", token,
            ))
            chain = [h["change_type"] for h in snapshot["history"]]
            if phase == 1:
                require(chain == ["created", "deduplicated"] and snapshot["version"] == 1
                        and snapshot["occurrence_count"] == 2 and snapshot["status"] == "open",
                        "The first shift did not produce a single duplicate detection")
            else:
                old = next(r["audit"] for r in records if "audit" in r)
                require(snapshot["id"] == old["id"] and snapshot["version"] == 2
                        and chain[:2] == ["created", "deduplicated"] and len(chain) == 3
                        and snapshot["status"] in ("resolved", "monitoring", "escalated"),
                        "The second shift did not evolve the same incident")
            records.append(dict(at=datetime.now(UTC).isoformat(), session=phase,
                                run=token, mode=mode, audit=snapshot))
    logs = ROOT / "logs"
    logs.mkdir(exist_ok=True)
    artifacts = {
        "demo_multisession_report.md": report(token, mode, records, briefs),
        "demo_multisession_transcript.log": "".join(
            json.dumps(row, ensure_ascii=False) + "\n" for row in records
        ),
    }
    for filename, contents in artifacts.items():
        temp = logs / f"{token}.tmp"
        temp.write_text(contents, encoding="utf8")
        temp.replace(logs / filename)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session", type=int, choices=[1, 2])
    parser.add_argument("--token")
    parser.add_argument("--audit", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--mode", choices=["live-llm", "deterministic"], default="live-llm")
    args = parser.parse_args()
    if args.audit:
        print(json.dumps(audit(args.token), default=str))
    elif args.session:
        client(args.session, args.token, args.mode)
    else:
        try:
            demo(args.mode)
        except subprocess.CalledProcessError as error:
            print(f"Compose failed with code {error.returncode}.", file=sys.stderr)
            print("Check Hermes, MCP discovery and the tagged audit history.", file=sys.stderr)
            raise SystemExit(1) from None
