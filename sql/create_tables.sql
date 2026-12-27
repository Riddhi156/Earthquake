-- =====================================================================
-- create_tables.sql  -  Normalized (3NF) schema: USGS earthquakes + Open-Meteo weather
-- Dialect: SQLite (also valid on Postgres/Databricks SQL with trivial type swaps).
-- Run:  python src/load_raw.py   (applies this script automatically)
-- =====================================================================
PRAGMA foreign_keys = ON;

-- ---------- Ingestion audit -------------------------------------------------
-- One row per landing-zone file. UNIQUE(sha256) makes file loads idempotent.
CREATE TABLE IF NOT EXISTS source_files (
    file_id        INTEGER PRIMARY KEY AUTOINCREMENT,
    source         TEXT    NOT NULL CHECK (source IN ('usgs', 'open-meteo')),
    file_name      TEXT    NOT NULL UNIQUE,
    sha256         TEXT    NOT NULL UNIQUE,
    record_count   INTEGER NOT NULL,
    loaded_at_utc  TEXT    NOT NULL
);

-- ---------- Lookup (reference) tables --------------------------------------
CREATE TABLE IF NOT EXISTS networks (            -- USGS contributing network, e.g. 'us', 'ci'
    network_id  INTEGER PRIMARY KEY AUTOINCREMENT,
    net_code    TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS magnitude_types (     -- 'mb', 'ml', 'mww', ...
    mag_type_id INTEGER PRIMARY KEY AUTOINCREMENT,
    mag_type    TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS event_types (         -- 'earthquake', 'quarry blast', ...
    event_type_id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_type    TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS review_statuses (     -- 'automatic' | 'reviewed'
    status_id INTEGER PRIMARY KEY AUTOINCREMENT,
    status    TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS weather_codes (       -- WMO weather interpretation codes
    weather_code INTEGER PRIMARY KEY,
    description  TEXT NOT NULL,
    severity     TEXT NOT NULL CHECK (severity IN ('calm', 'moderate', 'severe'))
);

-- ---------- Core entities ---------------------------------------------------
-- A coordinate pair. Elevation depends only on the location, so it lives here (3NF).
CREATE TABLE IF NOT EXISTS locations (
    location_id INTEGER PRIMARY KEY AUTOINCREMENT,
    latitude    REAL NOT NULL CHECK (latitude  BETWEEN  -90 AND  90),
    longitude   REAL NOT NULL CHECK (longitude BETWEEN -180 AND 180),
    elevation_m REAL,
    UNIQUE (latitude, longitude)
);

CREATE TABLE IF NOT EXISTS earthquakes (
    event_id          TEXT PRIMARY KEY,           -- USGS id, e.g. 'us7000u8tp' (natural key)
    location_id       INTEGER NOT NULL REFERENCES locations(location_id),
    network_id        INTEGER NOT NULL REFERENCES networks(network_id),
    event_type_id     INTEGER NOT NULL REFERENCES event_types(event_type_id),
    mag_type_id       INTEGER          REFERENCES magnitude_types(mag_type_id),
    status_id         INTEGER NOT NULL REFERENCES review_statuses(status_id),
    magnitude         REAL,
    depth_km          REAL,
    place             TEXT,
    event_time_utc    TEXT NOT NULL,              -- ISO-8601
    updated_time_utc  TEXT NOT NULL,              -- USGS 'updated'; drives dedup
    significance      INTEGER,
    felt_reports      INTEGER,
    cdi               REAL,
    mmi               REAL,
    alert_level       TEXT CHECK (alert_level IN ('green', 'yellow', 'orange', 'red') OR alert_level IS NULL),
    tsunami_flag      INTEGER NOT NULL DEFAULT 0 CHECK (tsunami_flag IN (0, 1)),
    station_count     INTEGER,
    azimuthal_gap     REAL,
    rms               REAL,
    detail_url        TEXT,
    source_file_id    INTEGER NOT NULL REFERENCES source_files(file_id),
    first_loaded_utc  TEXT NOT NULL,
    last_loaded_utc   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_eq_time ON earthquakes(event_time_utc);
CREATE INDEX IF NOT EXISTS ix_eq_loc  ON earthquakes(location_id);

-- Append-only history of every distinct revision of an event (USGS revises magnitudes).
CREATE TABLE IF NOT EXISTS earthquake_revisions (
    event_id         TEXT    NOT NULL REFERENCES earthquakes(event_id),
    updated_time_utc TEXT    NOT NULL,
    magnitude        REAL,
    status_id        INTEGER NOT NULL REFERENCES review_statuses(status_id),
    source_file_id   INTEGER NOT NULL REFERENCES source_files(file_id),
    PRIMARY KEY (event_id, updated_time_utc)
);

-- Weather at the epicentre, from Open-Meteo "current" conditions.
CREATE TABLE IF NOT EXISTS weather_observations (
    observation_id   INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id         TEXT    NOT NULL REFERENCES earthquakes(event_id),
    observed_time_utc TEXT   NOT NULL,
    temperature_c    REAL,
    apparent_temp_c  REAL,
    humidity_pct     REAL,
    precipitation_mm REAL,
    cloud_cover_pct  REAL,
    pressure_hpa     REAL,
    wind_speed_kmh   REAL,
    wind_gusts_kmh   REAL,
    wind_direction_deg REAL,
    weather_code     INTEGER REFERENCES weather_codes(weather_code),
    source_file_id   INTEGER NOT NULL REFERENCES source_files(file_id),
    UNIQUE (event_id, observed_time_utc)          -- dedup key for weather
);
CREATE INDEX IF NOT EXISTS ix_wx_event ON weather_observations(event_id);

-- ---------- Seed: WMO weather codes (Open-Meteo) ---------------------------
INSERT OR IGNORE INTO weather_codes (weather_code, description, severity) VALUES
 (0,'Clear sky','calm'),(1,'Mainly clear','calm'),(2,'Partly cloudy','calm'),(3,'Overcast','calm'),
 (45,'Fog','moderate'),(48,'Depositing rime fog','moderate'),
 (51,'Light drizzle','calm'),(53,'Moderate drizzle','calm'),(55,'Dense drizzle','moderate'),
 (56,'Light freezing drizzle','moderate'),(57,'Dense freezing drizzle','severe'),
 (61,'Slight rain','calm'),(63,'Moderate rain','moderate'),(65,'Heavy rain','severe'),
 (66,'Light freezing rain','moderate'),(67,'Heavy freezing rain','severe'),
 (71,'Slight snow','moderate'),(73,'Moderate snow','moderate'),(75,'Heavy snow','severe'),
 (77,'Snow grains','moderate'),
 (80,'Slight rain showers','calm'),(81,'Moderate rain showers','moderate'),(82,'Violent rain showers','severe'),
 (85,'Slight snow showers','moderate'),(86,'Heavy snow showers','severe'),
 (95,'Thunderstorm','severe'),(96,'Thunderstorm with slight hail','severe'),(99,'Thunderstorm with heavy hail','severe');
