# ER Diagram - Normalized (3NF) schema

Implemented in [`sql/create_tables.sql`](../sql/create_tables.sql). Renders on GitHub (Mermaid).

```mermaid
erDiagram
    SOURCE_FILES ||--o{ EARTHQUAKES : "loaded from"
    SOURCE_FILES ||--o{ WEATHER_OBSERVATIONS : "loaded from"
    SOURCE_FILES ||--o{ EARTHQUAKE_REVISIONS : "loaded from"
    LOCATIONS ||--o{ EARTHQUAKES : "epicentre of"
    NETWORKS ||--o{ EARTHQUAKES : "reported by"
    EVENT_TYPES ||--o{ EARTHQUAKES : "classified as"
    MAGNITUDE_TYPES ||--o{ EARTHQUAKES : "measured with"
    REVIEW_STATUSES ||--o{ EARTHQUAKES : "has status"
    EARTHQUAKES ||--o{ EARTHQUAKE_REVISIONS : "revised as"
    REVIEW_STATUSES ||--o{ EARTHQUAKE_REVISIONS : "had status"
    EARTHQUAKES ||--o{ WEATHER_OBSERVATIONS : "observed at epicentre"
    WEATHER_CODES ||--o{ WEATHER_OBSERVATIONS : "describes"

    SOURCE_FILES {
        int file_id PK
        text source
        text file_name UK
        text sha256 UK
        int record_count
        text loaded_at_utc
    }
    LOCATIONS {
        int location_id PK
        real latitude UK
        real longitude UK
        real elevation_m
    }
    NETWORKS { int network_id PK
        text net_code UK }
    EVENT_TYPES { int event_type_id PK
        text event_type UK }
    MAGNITUDE_TYPES { int mag_type_id PK
        text mag_type UK }
    REVIEW_STATUSES { int status_id PK
        text status UK }
    WEATHER_CODES {
        int weather_code PK
        text description
        text severity
    }
    EARTHQUAKES {
        text event_id PK "USGS id"
        int location_id FK
        int network_id FK
        int event_type_id FK
        int mag_type_id FK
        int status_id FK
        real magnitude
        real depth_km
        text place
        text event_time_utc
        text updated_time_utc
        int significance
        int felt_reports
        real cdi
        real mmi
        text alert_level
        int tsunami_flag
        int station_count
        real azimuthal_gap
        real rms
        text detail_url
        int source_file_id FK
    }
    EARTHQUAKE_REVISIONS {
        text event_id PK,FK
        text updated_time_utc PK
        real magnitude
        int status_id FK
        int source_file_id FK
    }
    WEATHER_OBSERVATIONS {
        int observation_id PK
        text event_id FK
        text observed_time_utc "UK with event_id"
        real temperature_c
        real apparent_temp_c
        real humidity_pct
        real precipitation_mm
        real cloud_cover_pct
        real pressure_hpa
        real wind_speed_kmh
        real wind_gusts_kmh
        real wind_direction_deg
        int weather_code FK
        int source_file_id FK
    }
```

## Why this is 3NF

* **1NF** - GeoJSON `geometry.coordinates` (array) and nested `properties` are flattened to atomic columns.
* **2NF** - every table has a single-column key (or, for `earthquake_revisions`, both key columns are used by every attribute).
* **3NF** - no transitive dependencies. Repeating descriptive values were extracted into lookup tables
  (`networks`, `event_types`, `magnitude_types`, `review_statuses`, `weather_codes`); `elevation_m` depends only on the
  coordinates so it lives in `locations`, not on the earthquake or weather row.
* `region` (country/state parsed from the free-text `place`) is **derived**, so it is not stored here; it is computed in the
  star-schema `dim_location`.
