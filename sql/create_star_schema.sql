-- =====================================================================
-- create_star_schema.sql - Dimensional model (Gold layer)
-- Grain of fact_earthquake: ONE ROW PER USGS EARTHQUAKE EVENT, with the weather
-- snapshot observed at its epicentre.
-- =====================================================================
DROP TABLE IF EXISTS fact_earthquake;
DROP TABLE IF EXISTS dim_date;
DROP TABLE IF EXISTS dim_hour;
DROP TABLE IF EXISTS dim_location;
DROP TABLE IF EXISTS dim_magnitude_class;
DROP TABLE IF EXISTS dim_source;
DROP TABLE IF EXISTS dim_weather;

CREATE TABLE dim_date (
    date_key     INTEGER PRIMARY KEY,         -- yyyymmdd
    full_date    TEXT NOT NULL,
    year         INTEGER NOT NULL,
    quarter      INTEGER NOT NULL,
    month        INTEGER NOT NULL,
    month_name   TEXT NOT NULL,
    day          INTEGER NOT NULL,
    day_of_week  TEXT NOT NULL,
    is_weekend   INTEGER NOT NULL
);

CREATE TABLE dim_hour (
    hour_key     INTEGER PRIMARY KEY,         -- 0..23 (UTC)
    part_of_day  TEXT NOT NULL                -- Night / Morning / Afternoon / Evening
);

CREATE TABLE dim_location (
    location_key INTEGER PRIMARY KEY,         -- = locations.location_id
    latitude     REAL NOT NULL,
    longitude    REAL NOT NULL,
    elevation_m  REAL,
    region       TEXT NOT NULL,               -- parsed from USGS 'place' (country / state / ocean)
    hemisphere_ns TEXT NOT NULL,
    hemisphere_ew TEXT NOT NULL
);

CREATE TABLE dim_magnitude_class (
    mag_class_key INTEGER PRIMARY KEY,
    class_name    TEXT NOT NULL,
    min_mag       REAL NOT NULL,
    max_mag       REAL NOT NULL               -- exclusive
);

CREATE TABLE dim_source (
    source_key    INTEGER PRIMARY KEY AUTOINCREMENT,
    network       TEXT NOT NULL,
    event_type    TEXT NOT NULL,
    mag_type      TEXT NOT NULL,
    review_status TEXT NOT NULL,
    UNIQUE (network, event_type, mag_type, review_status)
);

CREATE TABLE dim_weather (
    weather_key  INTEGER PRIMARY KEY,         -- WMO code; -1 = unknown
    description  TEXT NOT NULL,
    severity     TEXT NOT NULL
);

CREATE TABLE fact_earthquake (
    event_id        TEXT PRIMARY KEY,         -- degenerate dimension
    date_key        INTEGER NOT NULL REFERENCES dim_date(date_key),
    hour_key        INTEGER NOT NULL REFERENCES dim_hour(hour_key),
    location_key    INTEGER NOT NULL REFERENCES dim_location(location_key),
    mag_class_key   INTEGER NOT NULL REFERENCES dim_magnitude_class(mag_class_key),
    source_key      INTEGER NOT NULL REFERENCES dim_source(source_key),
    weather_key     INTEGER NOT NULL REFERENCES dim_weather(weather_key),
    -- earthquake measures
    magnitude       REAL,
    depth_km        REAL,
    significance    INTEGER,
    felt_reports    INTEGER,
    tsunami_flag    INTEGER,
    -- weather measures
    temperature_c   REAL,
    humidity_pct    REAL,
    precipitation_mm REAL,
    wind_speed_kmh  REAL,
    wind_gusts_kmh  REAL,
    pressure_hpa    REAL,
    -- derived
    compound_alert  TEXT NOT NULL CHECK (compound_alert IN ('HIGH','ELEVATED','NORMAL')),
    event_time_utc  TEXT NOT NULL
);
CREATE INDEX ix_fact_date ON fact_earthquake(date_key);
CREATE INDEX ix_fact_loc  ON fact_earthquake(location_key);
