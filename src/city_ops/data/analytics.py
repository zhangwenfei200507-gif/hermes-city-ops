"""Local calendar-day analytics. Undefined percentages are returned as null."""

import hashlib
import math
from datetime import date

import pandas as pd

from city_ops.data.pipeline import HEADLINE, OD
from city_ops.security.sanitizer import inspect_text, safe_text


def bounds(start, end):
    a, b = [pd.Timestamp(date.fromisoformat(day)) for day in (start, end)]
    if a > b:
        raise ValueError("End date precedes start date.")
    return a, b


def number(x):
    return None if pd.isna(x) else round(float(x), 4)


def change(value, baseline):
    return number(100 * (value / baseline - 1)) if pd.notna(baseline) and baseline > 0 else None


def headline(root, modes):
    data = pd.read_parquet(root / f"{HEADLINE}_clean.parquet").set_index("date").sort_index()
    if modes is None:
        return data
    if not modes or not set(modes) <= set(data.columns) or len(set(modes)) != len(modes):
        raise ValueError("Unknown or duplicate transit mode.")
    return data[modes]


def summary(root, start, end, modes):
    a, b = bounds(start, end)
    data = headline(root, modes)
    current = data.loc[a:b]
    daily = current.sum(axis=1, min_count=1).dropna()
    if daily.empty:
        raise ValueError("No ridership data for these dates.")
    previous = data.loc[a - (b - a) - pd.Timedelta(days=1) : a - pd.Timedelta(days=1)]
    prior = previous.sum(axis=1, min_count=1).dropna()
    total = int(daily.sum())
    weekend = daily.index.day_of_week >= 5
    days = (b - a).days + 1
    return dict(
        total=total,
        days_observed=len(daily),
        missing_cells=int(current.isna().sum().sum()),
        daily_mean=number(daily.mean()),
        weekday_mean=number(daily[~weekend].mean()),
        weekend_mean=number(daily[weekend].mean()),
        change_pct=change(total, prior.sum()) if len(daily) == len(prior) == days else None,
        shares_pct={
            k: number(v / total * 100) if total else None
            for k, v in current.sum(min_count=1).items()
        },
        max_date=daily.idxmax().date().isoformat(),
        min_date=daily.idxmin().date().isoformat(),
    )


def baselines(data, days=28):
    """Compute weekday and weekend baselines excluding the observation day."""
    mean, std = [], []
    for weekend in (True, False):
        group = data[(data.index.day_of_week >= 5) == weekend].astype(float)
        rolling = group.rolling(f"{days}D", closed="left", min_periods=2)
        mean.append(rolling.mean())
        std.append(rolling.std(ddof=0))
    return pd.concat(mean).sort_index(), pd.concat(std).sort_index()


def anomalies(root, start, end, baseline_days, z_threshold, pct_drop_threshold, modes):
    a, b = bounds(start, end)
    if not (
        2 <= baseline_days <= 366 and 0 < z_threshold <= 100 and -100 <= pct_drop_threshold < 0
    ):
        raise ValueError("Invalid baseline window or anomaly thresholds.")
    data = headline(root, modes)
    hits = []
    if data.loc[a:b].empty:
        raise ValueError("No ridership data for these dates.")
    means, stds = baselines(data, baseline_days)
    for day, row in data.loc[a:b].astype(float).iterrows():
        for mode, value in row.dropna().items():
            base = means.at[day, mode]
            if pd.isna(base):
                continue
            std = stds.at[day, mode]
            z = number((value - base) / std) if std > 0 else None
            pct = change(value, base)
            if not (
                (z is not None and abs(z) >= z_threshold)
                or (pct is not None and pct <= pct_drop_threshold)
            ):
                continue
            level = max(abs(z or 0), abs(pct or 0) / 10)
            severity = (
                "critical"
                if level >= 5
                else "high"
                if level >= 3
                else "medium"
                if level >= 2
                else "low"
            )
            stamp = day.date().isoformat()
            hits.append(
                dict(
                    incident_key=f"{HEADLINE}:{mode}:{stamp}",
                    date=stamp,
                    mode=mode,
                    baseline_value=number(base),
                    observed_value=int(value),
                    deviation_pct=pct,
                    z_score=z,
                    severity=severity,
                )
            )
    return {"anomalies": sorted(hits, key=lambda row: (row["date"], row["mode"]))}


def _od_rows(root, start, end):
    a, b = bounds(start, end)
    df = pd.read_parquet(
        root / f"{OD}_clean.parquet", filters=[("date", ">=", a), ("date", "<=", b)]
    )
    df = df.dropna(subset=["ridership"]).astype({"ridership": "int64"})
    for col in ("origin", "destination"):
        names = {s: inspect_text(s, 100).text for s in df[col].unique()}
        df[col] = df[col].map(names)
        df = df[df[col] != ""].copy()
    return df


def drilldown(root, start, end, station, top_k, *, hourly=False):
    if not 1 <= top_k <= 50:
        raise ValueError("top_k must be between 1 and 50.")
    df = _od_rows(root, start, end)
    station_names = sorted(set(df.origin) | set(df.destination)) if hourly else []
    if station:
        target = safe_text(station, 100).casefold()
        if not df.empty:
            matches = (df.origin.str.casefold() == target) | (
                df.destination.str.casefold() == target
            )
            df = df[matches]

    if df.empty:
        return {
            "total": 0, "peak_hours": [], "stations": [], "corridors": [],
            "external_data": True, "station_names": station_names,
            "hourly": [{"time": f"{h:02d}:00", "ridership": 0} for h in range(24)],
        }

    def top(keys):
        return (
            df.groupby(keys, as_index=False)
            .ridership.sum()
            .nlargest(top_k, "ridership")
            .to_dict("records")
        )

    # A station can appear on only one side. Sum endpoints without nullable index alignment.
    endpoints = [df.groupby(col).ridership.sum() for col in ("origin", "destination")]
    stations = pd.concat(endpoints).groupby(level=0).sum()
    result = dict(
        total=int(df.ridership.sum()),
        peak_hours=top(["time"]),
        stations=[{"station": k, "ridership": int(v)} for k, v in stations.nlargest(top_k).items()],
        corridors=top(["origin", "destination"]),
        external_data=True,
    )
    if hourly:
        volumes = df.groupby("time").ridership.sum()
        result["hourly"] = [
            {"time": f"{h:02d}:00", "ridership": int(volumes.get(f"{h:02d}:00", 0))}
            for h in range(24)
        ]
        result["station_names"] = station_names
    return result




# Schematic east/south coordinates, compressed outside the downtown core.
_LINES = [
    [
        ("Batu Caves", 2, -10), ("Taman Wahyu", 1, -8.8), ("Kampung Batu", 0, -7.6),
        ("Batu Kentonmen", -0.5, -6.3), ("Sentul", -0.9, -5), ("Putra", -1.8, -3.9),
        ("Bank Negara", -2, -2.5), ("Kuala Lumpur", -2.3, -0.8), ("KL Sentral", -3, 1),
        ("Mid Valley", -2, 2.4), ("Seputeh", -1, 3.3), ("Salak Selatan", 0.6, 4),
        ("Bandar Tasik Selatan", 2, 4.8), ("Serdang", 3.5, 5.7), ("Kajang", 5.6, 6),
        ("Kajang 2", 6.7, 6.7), ("UKM", 7.8, 7.4), ("Bangi", 8.8, 8.2),
        ("Batang Benar", 10, 8.8), ("Nilai", 11, 9.6), ("Labu", 12, 10.4),
        ("Tiroi", 13, 11.2), ("Seremban", 14, 12), ("Senawang", 15, 12.8),
        ("Sungai Gadut", 16, 13.6), ("Rembau", 17, 14.4), ("Pulau Sebang", 18, 15.2),
    ],
    [
        ("Tanjong Malim", -14, -13), ("Kuala Kubu Bharu", -13, -12), ("Rasa", -12, -11),
        ("Batang Kali", -11, -10), ("Serendah", -10, -9), ("Rawang", -9, -8),
        ("Kuang", -8.5, -6.6), ("Sungai Buloh", -8, -5.2), ("Kepong Sentral", -6.4, -5),
        ("Kepong", -5, -4.7), ("Segambut", -3.5, -4.4), ("Putra", -1.8, -3.9),
        ("Bank Negara", -2, -2.5), ("Kuala Lumpur", -2.3, -0.8), ("KL Sentral", -3, 1),
        ("Abdullah Hukum", -4.6, 1.6), ("Angkasapuri", -6.1, 2), ("Pantai Dalam", -7, 3),
        ("Petaling", -8, 4), ("Jalan Templer", -9.5, 4.2), ("Kampung Dato Harun", -11, 4),
        ("Seri Setia", -12, 3), ("Setia Jaya", -13, 2), ("Subang Jaya", -14.5, 1.8),
        ("Batu Tiga", -15.8, 2.5), ("Shah Alam", -17, 3.2), ("Padang Jawa", -18, 4.2),
        ("Bukit Badak", -19, 5), ("Klang", -20, 5.9), ("Teluk Pulai", -21, 6.8),
        ("Teluk Gadong", -22, 7.7), ("Kampung Raja Uda", -23, 8.6),
        ("Jalan Kastam", -24, 9.5), ("Pelabuhan Klang", -25, 10.4),
    ],
    [("Subang Jaya", -14.5, 1.8), ("Terminal Skypark", -14, -2.5)],
]
_COORDS = {name.casefold(): (x, z) for line in _LINES for name, x, z in line}


def _coordinates(name):
    key = name.casefold().replace("sg. ", "sungai ").replace("kg. ", "kampung ")
    if key in _COORDS:
        x, z = _COORDS[key]
        return {"x": x, "z": z, "mapped": True}
    seed = int.from_bytes(hashlib.sha256(key.encode()).digest()[:4])
    theta = math.tau * seed / 2**32
    return {"x": round(22 * math.cos(theta), 3), "z": round(17 * math.sin(theta), 3),
            "mapped": False}


def od_frames(root, day):
    """Count trips once per network and once per endpoint for station activity."""
    rows = _od_rows(root, day, day)
    names = sorted(set(rows.origin) | set(rows.destination))
    totals = dict.fromkeys(names, 0)
    frames = [
        dict(time=f"{h:02d}:00", total=0, stations=dict.fromkeys(names, 0),
             corridors=[], station_corridors={})
        for h in range(24)
    ]
    flows = rows.groupby(["time", "origin", "destination"]).ridership.sum()
    for (stamp, origin, destination), volume in flows.sort_values(
        ascending=False, kind="stable"
    ).items():
        frame = frames[int(stamp[:2])]
        count = int(volume)
        frame["total"] += count
        route = dict(origin=origin, destination=destination, ridership=count)
        if len(frame["corridors"]) < 10:
            frame["corridors"].append(route)
        for station in (origin, destination):
            totals[station] += count
            frame["stations"][station] += count
        for station in {origin, destination}:
            top = frame["station_corridors"].setdefault(station, [])
            if len(top) < 5:
                top.append(route)
    return dict(
        date=day, total=int(rows.ridership.sum()), hourly_frames=frames,
        station_totals=totals, coordinates={name: _coordinates(name) for name in names},
        lines=[[[x, z] for _, x, z in line] for line in _LINES], external_data=True,
    )
