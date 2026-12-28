"""
api/index.py - Vercel serverless entry point (Flask).

Vercel's filesystem is read-only except /tmp and instances are ephemeral, so:
  * the SQLite DB lives in /tmp and is (re)built on a cold start from the sample files bundled in landing_zone/
  * POST /api/refresh pulls LIVE data (USGS + Open-Meteo) into /tmp and rebuilds the DB
For durable storage use the Databricks pipeline (docs/databricks_setup.md).

Routes: GET /api/events  GET /api/health  POST /api/refresh   (the dashboard is public/index.html)
"""
from __future__ import annotations

import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path

from flask import Flask, jsonify, request

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import ingest  # noqa: E402
import load_raw  # noqa: E402
import transform_star  # noqa: E402

TMP = Path(tempfile.gettempdir()) / "quake"
DB = TMP / "quake.db"
LANDING = TMP / "landing_zone"

app = Flask(__name__)


def rebuild_db() -> None:
    """Load every file currently in the /tmp landing zone and rebuild the star schema."""
    load_raw.main(["--db", str(DB), "--landing-zone", str(LANDING)])
    transform_star.main(["--db", str(DB)])


def ensure_db() -> None:
    if DB.exists():
        return
    TMP.mkdir(parents=True, exist_ok=True)
    shutil.copytree(ROOT / "landing_zone", LANDING, dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns("_checkpoints", ".gitkeep"))
    rebuild_db()


QUERY = """
SELECT f.event_id, f.event_time_utc AS time, f.magnitude, f.depth_km, f.significance, f.tsunami_flag,
       f.temperature_c, f.humidity_pct, f.precipitation_mm, f.wind_speed_kmh, f.wind_gusts_kmh,
       f.pressure_hpa, f.compound_alert, l.latitude, l.longitude, l.region,
       w.description AS weather, w.severity AS weather_severity, mc.class_name AS mag_class
FROM fact_earthquake f
JOIN dim_location l USING (location_key)
JOIN dim_weather w USING (weather_key)
JOIN dim_magnitude_class mc USING (mag_class_key)
ORDER BY f.event_time_utc DESC
"""


@app.get("/api/events")
def events():
    ensure_db()
    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    rows = [dict(r) for r in con.execute(QUERY)]
    con.close()
    return jsonify({"count": len(rows), "events": rows})


@app.post("/api/refresh")
def refresh():
    ensure_db()
    hours = max(1, min(int(request.args.get("hours", 48)), 168))
    mag = max(0.0, min(float(request.args.get("min_magnitude", 4)), 9))
    # Smaller batches keep us inside the serverless time limit.
    code = ingest.main(["--hours", str(hours), "--min-magnitude", str(mag), "--limit", "200",
                        "--landing-zone", str(LANDING)])
    if code != 0:
        return jsonify({"ok": False, "error": "Upstream API unavailable, showing existing data"}), 502
    rebuild_db()
    return jsonify({"ok": True})


@app.get("/api/health")
def health():
    return jsonify({"status": "ok"})
