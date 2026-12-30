"""Download, clean, and optionally auto-watch Malaysian public transit Parquet data.

Usage:
  - One-shot fetch & clean: python scripts/fetch_and_clean_data.py --year 2026 --days 90
  - Scheduled auto-sync daemon: python scripts/fetch_and_clean_data.py --watch
"""

from __future__ import annotations

import argparse
import json
import os
import signal
import sys
import threading
from datetime import date
from pathlib import Path

import pandas as pd

from city_ops.config import PROJECT_ROOT, get_settings
from city_ops.data.agentic_cleaner import (
    TransitAgenticCleaner,
    TransitOntology,
    ensure_decisions_table,
    persist_decisions,
)
from city_ops.data.pipeline import OD, run, sync_datasets

SCRIPTS_DIR = str(PROJECT_ROOT / "scripts")
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

HEARTBEAT_FILE = Path(os.getenv("SYNC_HEARTBEAT_FILE", "/tmp/data_sync_healthy"))
_STOP = threading.Event()


def _touch_heartbeat() -> None:
    try:
        HEARTBEAT_FILE.parent.mkdir(parents=True, exist_ok=True)
        HEARTBEAT_FILE.write_text("ok", encoding="utf-8")
    except OSError:
        pass


def _on_synced(report: dict) -> dict[str, object]:
    import bootstrap_ops_memory

    cfg = get_settings()
    triage_written = 0
    try:
        od_meta = report.get(OD) or {}
        raw_name = Path(od_meta.get("url", "komuter_2026.parquet")).name
        raw_od = cfg.resolve_path(cfg.data_raw_dir) / raw_name
        if raw_od.is_file() and od_meta.get("invalid_rows", 0) > 0:
            df = pd.read_parquet(raw_od)
            bad_names = ["", "unknown", "null", "nan"]
            o_bad = df["origin"].astype("string").str.strip().str.lower().isin(bad_names)
            d_bad = df["destination"].astype("string").str.strip().str.lower().isin(bad_names)
            t_bad = ~df["time"].astype("string").str.strip().str.fullmatch(
                r"(?:[01]\d|2[0-3]):00", na=False
            )
            sample_df = (
                df.loc[o_bad | d_bad | t_bad]
                .sort_values("date", ascending=False)
                .drop_duplicates(["origin", "destination", "time"])
                .head(5)
            )
            if not sample_df.empty:
                rows = [
                    {
                        "date": str(r.get("date"))[:10],
                        "time": r.get("time"),
                        "origin": r.get("origin"),
                        "destination": r.get("destination"),
                        "ridership": r.get("ridership"),
                    }
                    for r in sample_df.to_dict(orient="records")
                ]
                res = TransitAgenticCleaner(TransitOntology.load()).clean_od_batch(rows)
                triage_written = persist_decisions(
                    cfg.effective_database_url,
                    run_id=f"sync-{od_meta.get('end_date', 'latest')}",
                    dataset=OD,
                    rows=rows,
                    outcomes=res.get("outcomes", []),
                    is_dry_run=False,
                )
    except Exception as exc:
        print(
            json.dumps({"warning": "agentic_triage_failed", "error": type(exc).__name__}),
            file=sys.stderr,
            flush=True,
        )
        triage_written = 0

    try:
        boot = bootstrap_ops_memory.bootstrap(force=True)
        return {"memory": boot, "agentic_triage_logged": triage_written}
    except Exception as exc:
        print(
            json.dumps({"warning": "memory_sync_failed", "error": type(exc).__name__}),
            file=sys.stderr,
            flush=True,
        )
        return {"error": type(exc).__name__, "agentic_triage_logged": triage_written}


def run_watch_loop(*, interval_hours: float, days: int, once: bool, force: bool) -> None:
    signal.signal(signal.SIGTERM, lambda *_: _STOP.set())
    signal.signal(signal.SIGINT, lambda *_: _STOP.set())
    interval_s = max(60.0, interval_hours * 3600.0)
    while not _STOP.is_set():
        try:
            try:
                ensure_decisions_table(get_settings().effective_database_url)
            except Exception as exc:
                print(
                    json.dumps({"warning": "ensure_table_failed", "error": type(exc).__name__}),
                    file=sys.stderr,
                    flush=True,
                )
            outcome = sync_datasets(
                days=days,
                force=force,
                trigger="scheduler",
                interval_hours=interval_hours,
                on_synced=_on_synced,
            )
            _touch_heartbeat()
            print(
                json.dumps(
                    {
                        "status": outcome["status"],
                        "changed_datasets": outcome["changed_datasets"],
                        "last_checked_at": outcome["last_checked_at"],
                        "next_check_at": outcome["next_check_at"],
                    },
                    ensure_ascii=False,
                ),
                flush=True,
            )
        except Exception as exc:
            _touch_heartbeat()
            print(json.dumps({"status": "error", "error": type(exc).__name__}), file=sys.stderr)
        if once:
            break
        _STOP.wait(interval_s)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--year", type=int, default=date.today().year)
    parser.add_argument("--days", type=int, default=int(os.getenv("SYNC_OD_DAYS", "90")))
    parser.add_argument("--offline", action="store_true", help="Reuse local raw Parquet files")
    parser.add_argument("--watch", action="store_true", help="Run scheduled auto-sync daemon")
    parser.add_argument("--once", action="store_true", help="Run one sync check in --watch mode")
    parser.add_argument("--force", action="store_true", help="Force re-download in --watch mode")
    parser.add_argument(
        "--interval-hours",
        type=float,
        default=float(os.getenv("SYNC_INTERVAL_HOURS", "6")),
    )
    args = parser.parse_args()
    if args.watch:
        run_watch_loop(
            interval_hours=args.interval_hours,
            days=args.days,
            once=args.once,
            force=args.force,
        )
        return
    s = get_settings()
    report = run(
        s.resolve_path(s.data_raw_dir),
        s.resolve_path(s.data_processed_dir),
        year=args.year,
        days=args.days,
        offline=args.offline,
        headline_url=s.dataset_headline_url,
        od_url=s.dataset_komuter_od_url,
    )
    print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
