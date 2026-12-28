"""
ingest.py - Fetch live earthquakes (USGS) and weather at each epicentre (Open-Meteo)
and save the RAW responses to the landing zone.

    python src/ingest.py                       # last 24h, M>=2.5
    python src/ingest.py --hours 72 --min-magnitude 4

Output (never modified after writing - the landing zone is append-only):
    landing_zone/earthquakes/usgs_<UTC timestamp>.geojson
    landing_zone/weather/openmeteo_<UTC timestamp>.json

Resilience:
    * every HTTP call goes through `request_with_retry`
    * exponential backoff with jitter, capped at MAX_BACKOFF seconds
    * HTTP 429 / 5xx and network errors are retried; `Retry-After` is honoured
    * other 4xx errors fail fast (retrying will not help)
"""
from __future__ import annotations

import argparse
import json
import logging
import random
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

USGS_URL = "https://earthquake.usgs.gov/fdsnws/event/1/query"
OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"
WEATHER_VARS = [
    "temperature_2m", "relative_humidity_2m", "apparent_temperature",
    "precipitation", "weather_code", "cloud_cover", "pressure_msl",
    "wind_speed_10m", "wind_direction_10m", "wind_gusts_10m",
]
LANDING_ZONE = Path(__file__).resolve().parent.parent / "landing_zone"

MAX_RETRIES = 5
BASE_BACKOFF = 1.0      # seconds
MAX_BACKOFF = 60.0      # seconds
TIMEOUT = 30            # seconds per request
WEATHER_BATCH = 50      # Open-Meteo accepts many comma-separated coordinates
RETRYABLE_STATUS = {429, 500, 502, 503, 504}

log = logging.getLogger("ingest")


class IngestError(RuntimeError):
    pass


def request_with_retry(url: str, params: dict, session: requests.Session | None = None) -> requests.Response:
    """GET with retries, exponential backoff + jitter, and Retry-After support."""
    http = session or requests
    last_error: Exception | None = None
    for attempt in range(1, MAX_RETRIES + 1):
        wait = min(MAX_BACKOFF, BASE_BACKOFF * 2 ** (attempt - 1)) + random.uniform(0, 0.5)
        try:
            resp = http.get(url, params=params, timeout=TIMEOUT)
            if resp.status_code == 200:
                return resp
            if resp.status_code not in RETRYABLE_STATUS:
                raise IngestError(f"{url} -> HTTP {resp.status_code}: {resp.text[:200]}")
            retry_after = resp.headers.get("Retry-After")
            if retry_after and retry_after.isdigit():
                wait = min(MAX_BACKOFF, max(wait, int(retry_after)))
            last_error = IngestError(f"HTTP {resp.status_code}")
        except (requests.ConnectionError, requests.Timeout) as exc:
            last_error = exc
        if attempt == MAX_RETRIES:
            break
        log.warning("Attempt %d/%d failed (%s); retrying in %.1fs", attempt, MAX_RETRIES, last_error, wait)
        time.sleep(wait)
    raise IngestError(f"Giving up on {url} after {MAX_RETRIES} attempts: {last_error}")


def write_json(path: Path, payload: dict | list) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)  # atomic: readers never see half-written files


def fetch_earthquakes(hours: int, min_magnitude: float, limit: int, session) -> dict:
    end = datetime.now(timezone.utc)
    params = {
        "format": "geojson",
        "starttime": (end - timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%S"),
        "endtime": end.strftime("%Y-%m-%dT%H:%M:%S"),
        "minmagnitude": min_magnitude,
        "orderby": "time",
        "limit": limit,
    }
    return request_with_retry(USGS_URL, params, session).json()


def fetch_weather(quakes: dict, session) -> list[dict]:
    """One Open-Meteo call per batch of epicentres. Each result is tagged with its USGS event id."""
    features = quakes.get("features", [])
    results: list[dict] = []
    for i in range(0, len(features), WEATHER_BATCH):
        chunk = features[i:i + WEATHER_BATCH]
        params = {
            "latitude": ",".join(str(f["geometry"]["coordinates"][1]) for f in chunk),
            "longitude": ",".join(str(f["geometry"]["coordinates"][0]) for f in chunk),
            "current": ",".join(WEATHER_VARS),
            "timezone": "GMT",
            "wind_speed_unit": "kmh",
        }
        body = request_with_retry(OPEN_METEO_URL, params, session).json()
        body = body if isinstance(body, list) else [body]  # single location -> object
        if len(body) != len(chunk):
            raise IngestError(f"Open-Meteo returned {len(body)} results for {len(chunk)} locations")
        for feature, weather in zip(chunk, body):
            weather["usgs_event_id"] = feature["id"]
            results.append(weather)
        time.sleep(0.3)  # be polite between batches
    return results


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--hours", type=int, default=24, help="look-back window (default 24)")
    ap.add_argument("--min-magnitude", type=float, default=2.5)
    ap.add_argument("--limit", type=int, default=500, help="max earthquakes (USGS cap is 20000)")
    ap.add_argument("--landing-zone", type=Path, default=LANDING_ZONE)
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    session = requests.Session()
    session.headers["User-Agent"] = "earthquake-weather-pipeline/1.0"
    try:
        quakes = fetch_earthquakes(args.hours, args.min_magnitude, args.limit, session)
        n = len(quakes.get("features", []))
        log.info("USGS returned %d earthquakes", n)
        eq_path = args.landing_zone / "earthquakes" / f"usgs_{stamp}.geojson"
        write_json(eq_path, quakes)
        log.info("Saved %s", eq_path)
        if n == 0:
            log.warning("No earthquakes in window; skipping weather")
            return 0

        weather = fetch_weather(quakes, session)
        wx_path = args.landing_zone / "weather" / f"openmeteo_{stamp}.json"
        write_json(wx_path, {"fetched_at": stamp, "source": OPEN_METEO_URL, "results": weather})
        log.info("Saved %s (%d locations)", wx_path, len(weather))
    except IngestError as exc:
        log.error("%s", exc)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
