
import logging
import time
from datetime import datetime, timezone

import requests
from pymongo import ASCENDING

logger = logging.getLogger("hazardx.public_data")

USGS_URL = (
    "https://earthquake.usgs.gov/earthquakes/feed/v1.0/"
    "summary/all_day.geojson"
)

OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"

REQUEST_TIMEOUT = 20
WEATHER_REFRESH_SECONDS = 1800
MAX_WEATHER_LOOKUPS_PER_CYCLE = 12

session = requests.Session()
session.headers.update({
    "User-Agent": "HazardX-Global-Monitor/1.0"
})


def utc_now():
    return datetime.now(timezone.utc)


def fetch_earthquakes():
    """Fetch the latest global earthquake events from USGS."""

    response = session.get(
        USGS_URL,
        timeout=REQUEST_TIMEOUT
    )
    response.raise_for_status()

    payload = response.json()

    events = []

    for item in payload.get("features", []):
        properties = item.get("properties", {})
        geometry = item.get("geometry") or {}
        coordinates = geometry.get("coordinates") or []

        if len(coordinates) < 3:
            continue

        longitude, latitude, depth = coordinates[:3]

        if latitude is None or longitude is None:
            continue

        event_id = item.get("id")

        if not event_id:
            continue

        timestamp_ms = properties.get("time")

        event_time = (
            datetime.fromtimestamp(
                timestamp_ms / 1000,
                tz=timezone.utc
            )
            if timestamp_ms
            else utc_now()
        )

        magnitude = properties.get("mag")

        # This is a magnitude-based screening category,
        # not an ML prediction or official warning.
        if magnitude is None:
            category = "UNKNOWN"
        elif magnitude >= 6:
            category = "HIGH"
        elif magnitude >= 4:
            category = "MEDIUM"
        else:
            category = "LOW"

        events.append({
            "event_id": event_id,
            "source": "USGS",
            "hazard_type": "EARTHQUAKE",
            "magnitude": magnitude,
            "place": properties.get("place"),
            "latitude": float(latitude),
            "longitude": float(longitude),
            "depth_km": float(depth),
            "event_time": event_time.isoformat(),
            "magnitude_category": category,
            "event_url": properties.get("url"),
            "updated_at": utc_now().isoformat()
        })

    return events


def fetch_weather(latitude, longitude):
    """Fetch current weather for a geographic coordinate."""

    response = session.get(
        OPEN_METEO_URL,
        params={
            "latitude": latitude,
            "longitude": longitude,
            "current": (
                "temperature_2m,"
                "relative_humidity_2m,"
                "precipitation,"
                "rain,"
                "wind_speed_10m,"
                "weather_code"
            ),
            "timezone": "UTC"
        },
        timeout=REQUEST_TIMEOUT
    )

    response.raise_for_status()

    payload = response.json()
    current = payload.get("current", {})

    return {
        "source": "OPEN_METEO",
        "latitude": latitude,
        "longitude": longitude,
        "observed_at": current.get("time"),
        "temperature_c": current.get("temperature_2m"),
        "humidity_percent": current.get(
            "relative_humidity_2m"
        ),
        "precipitation_mm": current.get("precipitation"),
        "rain_mm": current.get("rain"),
        "wind_speed_kmh": current.get("wind_speed_10m"),
        "weather_code": current.get("weather_code"),
        "fetched_at": utc_now().isoformat()
    }


def refresh_public_data(db):
    """
    Fetch earthquakes and weather.

    Saves data into separate MongoDB collections.
    Does not send public API data into the existing
    32-feature Random Forest model.
    """

    earthquake_collection = db["public_earthquakes"]
    weather_collection = db["public_weather"]

    now = utc_now()

    stats = {
        "earthquakes_fetched": 0,
        "earthquakes_saved": 0,
        "weather_fetched": 0,
        "weather_failed": 0
    }

    events = fetch_earthquakes()

    stats["earthquakes_fetched"] = len(events)

    for event in events:
        earthquake_collection.update_one(
            {"event_id": event["event_id"]},
            {"$set": event},
            upsert=True
        )

    stats["earthquakes_saved"] = len(events)

    # Look up weather at the most recently updated
    # earthquake locations. Limit API calls per cycle.
    events.sort(
        key=lambda event: event["event_time"],
        reverse=True
    )

    checked = 0

    for event in events:
        if checked >= MAX_WEATHER_LOOKUPS_PER_CYCLE:
            break

        event_id = event["event_id"]

        previous = weather_collection.find_one(
            {"event_id": event_id},
            sort=[("fetched_at_utc", -1)]
        )

        if previous:
            try:
                previous_time = datetime.fromisoformat(
                    previous["fetched_at_utc"]
                )

                if (
                    now - previous_time
                ).total_seconds() < WEATHER_REFRESH_SECONDS:
                    continue

            except (ValueError, TypeError, KeyError):
                pass

        checked += 1

        try:
            weather = fetch_weather(
                event["latitude"],
                event["longitude"]
            )

            weather["event_id"] = event_id
            weather["earthquake_place"] = event["place"]
            weather["fetched_at_utc"] = now.isoformat()

            weather_collection.insert_one(weather)

            stats["weather_fetched"] += 1

        except requests.RequestException as exc:
            stats["weather_failed"] += 1
            logger.warning(
                "Weather lookup failed for %s: %s",
                event_id,
                exc
            )

    logger.info("Public data refresh: %s", stats)

    return {
        "success": True,
        "refreshed_at": now.isoformat(),
        **stats
    }


def public_data_worker(db, interval_seconds=300):
    """Run continuous public data collection."""

    logger.info("HazardX public data worker started.")

    while True:
        try:
            refresh_public_data(db)

        except Exception:
            logger.exception("Public data collection failed.")

        time.sleep(interval_seconds)


def start_public_data_worker(db):
    """Start a single background collection thread."""

    import threading

    worker = threading.Thread(
        target=public_data_worker,
        args=(db,),
        kwargs={"interval_seconds": 300},
        daemon=True,
        name="hazardx-public-data"
    )

    worker.start()

    return worker
