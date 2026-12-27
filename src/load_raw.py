"""
load_raw.py - Load raw landing-zone JSON into the normalized (3NF) SQLite database.

    python src/load_raw.py                 # loads every new file in landing_zone/
    python src/load_raw.py --db data/quake.db

Deduplication (see docs/dedup_strategy.md):
    1. File level   - sha256 of each file; an already-loaded file is skipped.
    2. Event level  - UPSERT on USGS event_id; a row is only replaced when the incoming
                      `updated` timestamp is NEWER. Every revision is kept in earthquake_revisions.
    3. Weather      - UNIQUE(event_id, observed_time_utc); repeats are ignored.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
log = logging.getLogger("load_raw")


def utc_iso(ms: int | None) -> str | None:
    if ms is None:
        return None
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def connect(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(db_path)
    con.execute("PRAGMA foreign_keys = ON")
    con.executescript((ROOT / "sql" / "create_tables.sql").read_text(encoding="utf-8"))
    return con


def lookup_id(con, table: str, id_col: str, val_col: str, value: str) -> int:
    con.execute(f"INSERT OR IGNORE INTO {table} ({val_col}) VALUES (?)", (value,))
    return con.execute(f"SELECT {id_col} FROM {table} WHERE {val_col} = ?", (value,)).fetchone()[0]


def register_file(con, source: str, path: Path, count: int) -> int | None:
    """Return file_id, or None if this exact content was already loaded."""
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    if con.execute("SELECT 1 FROM source_files WHERE sha256 = ?", (sha,)).fetchone():
        return None
    cur = con.execute(
        "INSERT INTO source_files (source, file_name, sha256, record_count, loaded_at_utc) VALUES (?,?,?,?,?)",
        (source, path.name, sha, count, now_iso()),
    )
    return cur.lastrowid


def load_earthquakes(con, path: Path) -> tuple[int, int, int]:
    data = json.loads(path.read_text(encoding="utf-8"))
    features = data.get("features", [])
    file_id = register_file(con, "usgs", path, len(features))
    if file_id is None:
        log.info("skip (already loaded) %s", path.name)
        return 0, 0, 0
    inserted = updated = ignored = 0
    ts = now_iso()
    for f in features:
        p, (lon, lat, depth) = f["properties"], f["geometry"]["coordinates"][:3]
        if p.get("mag") is None or p.get("time") is None:
            ignored += 1
            continue
        event_id, upd = f["id"], utc_iso(p.get("updated") or p["time"])
        existing = con.execute("SELECT updated_time_utc FROM earthquakes WHERE event_id=?", (event_id,)).fetchone()
        if existing and existing[0] >= upd:
            ignored += 1  # stale or identical revision
            continue

        con.execute("INSERT OR IGNORE INTO locations (latitude, longitude) VALUES (?,?)", (lat, lon))
        loc_id = con.execute("SELECT location_id FROM locations WHERE latitude=? AND longitude=?", (lat, lon)).fetchone()[0]
        net_id = lookup_id(con, "networks", "network_id", "net_code", p.get("net") or "unknown")
        et_id = lookup_id(con, "event_types", "event_type_id", "event_type", p.get("type") or "unknown")
        st_id = lookup_id(con, "review_statuses", "status_id", "status", p.get("status") or "unknown")
        mt_id = lookup_id(con, "magnitude_types", "mag_type_id", "mag_type", p["magType"]) if p.get("magType") else None
        row = (event_id, loc_id, net_id, et_id, mt_id, st_id, p["mag"], depth, p.get("place"),
               utc_iso(p["time"]), upd, p.get("sig"), p.get("felt"), p.get("cdi"), p.get("mmi"),
               p.get("alert"), int(bool(p.get("tsunami"))), p.get("nst"), p.get("gap"), p.get("rms"),
               p.get("detail"), file_id, ts, ts)
        if existing:
            con.execute("""UPDATE earthquakes SET location_id=?, network_id=?, event_type_id=?, mag_type_id=?,
                           status_id=?, magnitude=?, depth_km=?, place=?, event_time_utc=?, updated_time_utc=?,
                           significance=?, felt_reports=?, cdi=?, mmi=?, alert_level=?, tsunami_flag=?,
                           station_count=?, azimuthal_gap=?, rms=?, detail_url=?, source_file_id=?, last_loaded_utc=?
                           WHERE event_id=?""", row[1:22] + (ts, event_id))
            updated += 1
        else:
            con.execute("INSERT INTO earthquakes VALUES (" + ",".join("?" * 24) + ")", row)
            inserted += 1
        con.execute("INSERT OR IGNORE INTO earthquake_revisions VALUES (?,?,?,?,?)",
                    (event_id, upd, p["mag"], st_id, file_id))
    return inserted, updated, ignored


def load_weather(con, path: Path) -> tuple[int, int, int]:
    data = json.loads(path.read_text(encoding="utf-8"))
    results = data.get("results", [])
    file_id = register_file(con, "open-meteo", path, len(results))
    if file_id is None:
        log.info("skip (already loaded) %s", path.name)
        return 0, 0, 0
    inserted = ignored = 0
    for w in results:
        cur_w = w.get("current") or {}
        event_id = w.get("usgs_event_id")
        if not cur_w or not con.execute("SELECT 1 FROM earthquakes WHERE event_id=?", (event_id,)).fetchone():
            ignored += 1
            continue
        if w.get("elevation") is not None:
            con.execute("""UPDATE locations SET elevation_m=? WHERE location_id=
                           (SELECT location_id FROM earthquakes WHERE event_id=?)""", (w["elevation"], event_id))
        code = cur_w.get("weather_code")
        if code is not None and not con.execute("SELECT 1 FROM weather_codes WHERE weather_code=?", (code,)).fetchone():
            con.execute("INSERT INTO weather_codes VALUES (?,?,?)", (code, f"WMO code {code}", "moderate"))
        cur = con.execute(
            """INSERT OR IGNORE INTO weather_observations
               (event_id, observed_time_utc, temperature_c, apparent_temp_c, humidity_pct, precipitation_mm,
                cloud_cover_pct, pressure_hpa, wind_speed_kmh, wind_gusts_kmh, wind_direction_deg,
                weather_code, source_file_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (event_id, cur_w["time"] + ":00Z", cur_w.get("temperature_2m"), cur_w.get("apparent_temperature"),
             cur_w.get("relative_humidity_2m"), cur_w.get("precipitation"), cur_w.get("cloud_cover"),
             cur_w.get("pressure_msl"), cur_w.get("wind_speed_10m"), cur_w.get("wind_gusts_10m"),
             cur_w.get("wind_direction_10m"), code, file_id))
        inserted += cur.rowcount
        ignored += 1 - cur.rowcount
    return inserted, 0, ignored


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", type=Path, default=ROOT / "data" / "quake.db")
    ap.add_argument("--landing-zone", type=Path, default=ROOT / "landing_zone")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    con = connect(args.db)
    # Earthquakes first (weather rows reference them), oldest file first so newer revisions win.
    with con:
        for p in sorted((args.landing_zone / "earthquakes").glob("*.geojson")):
            log.info("%s: inserted=%d updated=%d ignored=%d", p.name, *load_earthquakes(con, p))
        for p in sorted((args.landing_zone / "weather").glob("*.json")):
            log.info("%s: inserted=%d updated=%d ignored=%d", p.name, *load_weather(con, p))
    con.close()


if __name__ == "__main__":
    main()
