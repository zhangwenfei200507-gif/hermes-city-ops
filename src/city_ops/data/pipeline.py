"""Public transit Parquet ingestion, cleaning, and HTTP HEAD watermark auto-sync."""

from __future__ import annotations

import json
import threading
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx
import pandas as pd
import pyarrow.parquet as pq

from city_ops.config import get_settings
from city_ops.security.sanitizer import inspect_text

HEADLINE = "ridership_headline"
OD = "ridership_od_komuter"
ROOT = "https://storage.data.gov.my/transportation/"
OD_KEYS = ["date", "time", "origin", "destination"]
SYNC_STATE_FILE = "sync_state.json"
_SYNC_LOCK = threading.Lock()


def _counts(values):
    numbers = values.apply(pd.to_numeric, errors="coerce")
    valid = numbers.ge(0) & numbers.lt(2**63) & numbers.mod(1).eq(0)
    cleaned = numbers.where(valid).astype("Int64")
    return cleaned, {
        "negative_cells": int(numbers.lt(0).sum().sum()),
        "missing_cells_handled": int(cleaned.isna().sum().sum()),
        "missing_input_cells": int(values.isna().sum().sum()),
    }


def _finish(frame, valid, keys, stats):
    kept = frame.loc[valid].drop_duplicates(keys, keep="last").sort_values(keys)
    stats.update(
        invalid_rows=int((~valid).sum()),
        duplicate_rows=int(valid.sum() - len(kept)),
        final_rows=len(kept),
    )
    return kept.reset_index(drop=True), stats


def clean_headline(frame):
    modes = frame.filter(regex=r"^(rail|bus)_[a-z0-9_]+$")
    if modes.empty:
        raise ValueError("No ridership mode columns found.")
    df, stats = _counts(modes)
    df["date"] = pd.to_datetime(frame.date, errors="coerce").dt.normalize()
    df["_valid"] = df[modes.columns].count(axis=1)
    df = df.sort_values("_valid", kind="stable")
    clean, stats = _finish(df, df.date.notna() & df["_valid"].gt(0), ["date"], stats)
    return clean.drop(columns="_valid"), stats


def clean_od(frame):
    df, stats = _counts(frame[["ridership"]])
    df["date"] = pd.to_datetime(frame.date, errors="coerce").dt.normalize()
    df["time"] = frame.time.astype("string").str.strip()
    valid = df.time.str.fullmatch(r"(?:[01]\d|2[0-3]):00", na=False)
    blocked = pd.Series(False, index=df.index)
    for column in ["origin", "destination"]:
        names = frame[column].astype("string")
        lookup = {name: inspect_text(name, 100) for name in names.dropna().unique()}
        blocked |= names.isin([k for k, v in lookup.items() if v.injection_detected])
        names = names.map({k: v.text for k, v in lookup.items()}).astype("string")
        df[column] = names
        valid &= names.notna() & ~names.str.lower().isin(["", "unknown", "null", "nan"])
    stats["injection_rows"] = int(blocked.sum())
    return _finish(df, valid & df.date.notna() & df.ridership.notna(), OD_KEYS, stats)


def _validate_url(url: str) -> str:
    if not url.startswith(ROOT) or not url.endswith(".parquet") or "?" in url:
        raise ValueError("Only whitelisted storage.data.gov.my Parquet URLs are permitted.")
    return url


def _normalize_od_template(od_url: str) -> str:
    return (
        ROOT + "ktmb/komuter_{year}.parquet"
        if od_url == ROOT + "ridership_od_komuter.parquet"
        else od_url
    )


def _fetch(url, path):
    temp = path.with_suffix(".part")
    try:
        with httpx.stream("GET", url, timeout=90) as response:
            response.raise_for_status()
            with temp.open("wb") as f:
                for chunk in response.iter_bytes():
                    f.write(chunk)
        pq.read_metadata(temp)
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def run(
    raw: Path,
    output: Path,
    *,
    year: int,
    days: int = 90,
    offline: bool = False,
    headline_url: str = ROOT + "ridership_headline.parquet",
    od_url: str = ROOT + "ktmb/komuter_{year}.parquet",
):
    if days < 0 or not 2023 <= year <= 9999:
        raise ValueError("Year must be >= 2023 and days cannot be negative.")
    raw.mkdir(parents=True, exist_ok=True)
    output.mkdir(parents=True, exist_ok=True)
    report = {}
    od_url = _normalize_od_template(od_url)
    sources = [
        (HEADLINE, headline_url, "Prasarana Malaysia, KTMB", clean_headline),
        (OD, od_url.replace("{year}", str(year)), "KTMB", clean_od),
    ]
    with TemporaryDirectory(dir=output) as staging:
        for name, url, credit, cleaner in sources:
            _validate_url(url)
            path = raw / Path(url).name
            if not offline:
                _fetch(url, path)
            count = pq.read_metadata(path).num_rows
            filters = None
            if name == OD and days:
                dates = pd.read_parquet(path, columns=["date"]).date
                latest = pd.to_datetime(dates, errors="coerce").max()
                if pd.isna(latest):
                    raise ValueError("Missing valid OD dates.")
                start = latest.normalize() - pd.Timedelta(days=days - 1)
                cutoff = start.to_pydatetime()
                if pd.api.types.is_string_dtype(dates.dtype):
                    cutoff = start.date().isoformat()
                filters = [("date", ">=", cutoff)]
            frame = pd.read_parquet(path, filters=filters)
            clean, stats = cleaner(frame)
            if clean.empty:
                raise ValueError(f"{name} produced no valid rows after cleaning.")
            clean.to_parquet(Path(staging) / f"{name}_clean.parquet", index=False)
            report[name] = dict(
                raw_rows=count,
                window_rows=len(frame),
                **stats,
                start_date=clean.date.min().date().isoformat(),
                end_date=clean.date.max().date().isoformat(),
                fields=list(clean.columns),
                url=url,
                license="CC BY 4.0",
                attribution=credit + " via data.gov.my · cleaned and filtered",
                catalogue="https://data.gov.my/data-catalogue/" + name,
            )
        for path in Path(staging).glob("*.parquet"):
            path.replace(output / path.name)
        dest = output / "data_quality_report.json"
        tmp = Path(staging) / dest.name
        tmp.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8")
        tmp.replace(dest)
    return report


def probe_remote(url: str, client: httpx.Client | None = None) -> dict[str, object]:
    """Send a lightweight HTTP HEAD probe to detect upstream dataset changes."""
    _validate_url(url)
    owns = client is None
    http = client or httpx.Client(timeout=20, follow_redirects=True)
    try:
        resp = http.head(url)
        return {
            "url": url,
            "status_code": resp.status_code,
            "etag": resp.headers.get("etag"),
            "last_modified": resp.headers.get("last-modified"),
            "content_length": resp.headers.get("content-length"),
        }
    finally:
        if owns:
            http.close()


def resolve_od_year(
    od_url_template: str,
    preferred_year: int | None = None,
    client: httpx.Client | None = None,
) -> tuple[int, dict[str, object]]:
    """Resolve the latest published annual KTMB Komuter year without year-boundary breaks."""
    template = _normalize_od_template(od_url_template)
    base_year = preferred_year or date.today().year
    owns = client is None
    http = client or httpx.Client(timeout=20, follow_redirects=True)
    try:
        last_probe: dict[str, object] = {}
        for candidate in (base_year, base_year - 1):
            if candidate < 2023:
                continue
            probe = probe_remote(template.replace("{year}", str(candidate)), client=http)
            last_probe = probe
            if probe["status_code"] == 200:
                return candidate, probe
        raise RuntimeError(
            f"Upstream Komuter Parquet unavailable (status={last_probe.get('status_code')})."
        )
    finally:
        if owns:
            http.close()


def read_sync_state(processed_dir: Path) -> dict[str, object] | None:
    path = processed_dir / SYNC_STATE_FILE
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _write_sync_state(processed_dir: Path, payload: dict[str, object]) -> None:
    processed_dir.mkdir(parents=True, exist_ok=True)
    dest = processed_dir / SYNC_STATE_FILE
    tmp = processed_dir / f".{SYNC_STATE_FILE}.tmp"
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(dest)


def _sig_key(probe: dict[str, object]) -> tuple[object, ...]:
    return (
        probe.get("url"),
        probe.get("etag"),
        probe.get("last_modified"),
        probe.get("content_length"),
    )


def _summarize_report(rep: dict[str, dict]) -> dict[str, dict]:
    return {
        k: {
            "end_date": v.get("end_date"),
            "raw_rows": v.get("raw_rows"),
            "final_rows": v.get("final_rows"),
            "invalid_rows": v.get("invalid_rows"),
            "duplicate_rows": v.get("duplicate_rows"),
            "missing_cells_handled": v.get("missing_cells_handled"),
            "injection_rows": v.get("injection_rows", 0),
        }
        for k, v in rep.items()
    }


def sync_datasets(
    raw_dir: Path | None = None,
    processed_dir: Path | None = None,
    *,
    year: int | None = None,
    days: int = 90,
    check_only: bool = False,
    force: bool = False,
    trigger: str = "manual",
    interval_hours: float = 6.0,
    headline_url: str | None = None,
    od_url: str | None = None,
    client: httpx.Client | None = None,
    on_synced=None,
) -> dict[str, object]:
    """Detect upstream updates via HTTP HEAD and run automated cleaning when changed."""
    if not 0 <= days <= 366:
        raise ValueError("days must be between 0 and 366.")
    cfg = get_settings()
    raw = raw_dir or cfg.resolve_path(cfg.data_raw_dir)
    processed = processed_dir or cfg.resolve_path(cfg.data_processed_dir)
    hl_url = _validate_url(headline_url or cfg.dataset_headline_url)
    od_tmpl = _normalize_od_template(od_url or cfg.dataset_komuter_od_url)

    with _SYNC_LOCK:
        now = datetime.now(UTC)
        prev = read_sync_state(processed) or {}
        prev_synced = prev.get("synced_signatures") or {}

        owns = client is None
        http = client or httpx.Client(timeout=20, follow_redirects=True)
        try:
            hl_probe = probe_remote(hl_url, client=http)
            if hl_probe["status_code"] != 200:
                raise RuntimeError(
                    f"Upstream headline Parquet unavailable (status={hl_probe['status_code']})."
                )
            resolved_year, od_probe = resolve_od_year(od_tmpl, year, client=http)
        finally:
            if owns:
                http.close()

        current_sigs = {HEADLINE: hl_probe, OD: od_probe}
        local_ok = all(
            (processed / name).is_file()
            for name in (
                f"{HEADLINE}_clean.parquet",
                f"{OD}_clean.parquet",
                "data_quality_report.json",
            )
        )
        first_baseline = local_ok and not prev_synced
        changed: list[str] = []
        if not local_ok:
            changed = [HEADLINE, OD]
        elif not first_baseline:
            changed = [
                k
                for k, p in current_sigs.items()
                if _sig_key(p) != _sig_key(prev_synced.get(k) or {})
            ]

        next_check = (now + timedelta(hours=interval_hours)).isoformat()
        report_path = processed / "data_quality_report.json"

        if check_only or (not force and not changed and local_ok):
            existing = (
                json.loads(report_path.read_text(encoding="utf-8"))
                if report_path.is_file()
                else {}
            )
            status = "update_available" if (check_only and (changed or force)) else "up_to_date"
            synced_sigs = current_sigs if (not check_only or first_baseline) else prev_synced
            last_synced = prev.get("last_synced_at") or (
                datetime.fromtimestamp(report_path.stat().st_mtime, UTC).isoformat()
                if report_path.is_file()
                else None
            )
            state = {
                "status": status,
                "trigger": trigger,
                "interval_hours": interval_hours,
                "resolved_year": resolved_year,
                "last_checked_at": now.isoformat(),
                "last_synced_at": last_synced,
                "next_check_at": next_check,
                "changed_datasets": changed if check_only else [],
                "remote_signatures": current_sigs,
                "synced_signatures": synced_sigs,
                "cleaning_summary": _summarize_report(existing),
            }
            _write_sync_state(processed, state)
            return state

        report = run(
            raw,
            processed,
            year=resolved_year,
            days=days,
            offline=False,
            headline_url=hl_url,
            od_url=od_tmpl,
        )
        memory_sync_result = on_synced(report) if on_synced is not None else None
        state = {
            "status": "synced",
            "trigger": trigger,
            "interval_hours": interval_hours,
            "resolved_year": resolved_year,
            "last_checked_at": now.isoformat(),
            "last_synced_at": datetime.now(UTC).isoformat(),
            "next_check_at": next_check,
            "changed_datasets": changed or [HEADLINE, OD],
            "remote_signatures": current_sigs,
            "synced_signatures": current_sigs,
            "cleaning_summary": _summarize_report(report),
            "memory_sync": memory_sync_result,
        }
        _write_sync_state(processed, state)
        return state
