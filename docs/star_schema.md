# Star Schema (Gold layer)

DDL: [`sql/create_star_schema.sql`](../sql/create_star_schema.sql) · Load logic: [`sql/transform_star.sql`](../sql/transform_star.sql)
(local SQLite) and [`src/databricks/03_gold.py`](../src/databricks/03_gold.py) (PySpark / Delta).

**Grain:** one row per earthquake event, carrying the latest weather observed at its epicentre.

```mermaid
erDiagram
    DIM_DATE ||--o{ FACT_EARTHQUAKE : date_key
    DIM_HOUR ||--o{ FACT_EARTHQUAKE : hour_key
    DIM_LOCATION ||--o{ FACT_EARTHQUAKE : location_key
    DIM_MAGNITUDE_CLASS ||--o{ FACT_EARTHQUAKE : mag_class_key
    DIM_SOURCE ||--o{ FACT_EARTHQUAKE : source_key
    DIM_WEATHER ||--o{ FACT_EARTHQUAKE : weather_key

    FACT_EARTHQUAKE {
        text event_id PK "degenerate dimension"
        int date_key FK
        int hour_key FK
        int location_key FK
        int mag_class_key FK
        int source_key FK
        int weather_key FK
        real magnitude "measure"
        real depth_km "measure"
        int significance "measure"
        int felt_reports "measure"
        int tsunami_flag "measure"
        real temperature_c "measure"
        real humidity_pct "measure"
        real precipitation_mm "measure"
        real wind_speed_kmh "measure"
        real wind_gusts_kmh "measure"
        real pressure_hpa "measure"
        text compound_alert "HIGH / ELEVATED / NORMAL"
        text event_time_utc
    }
    DIM_DATE { int date_key PK
        text full_date
        int year
        int quarter
        int month
        text month_name
        int day
        text day_of_week
        int is_weekend }
    DIM_HOUR { int hour_key PK
        text part_of_day }
    DIM_LOCATION { int location_key PK
        real latitude
        real longitude
        real elevation_m
        text region
        text hemisphere_ns
        text hemisphere_ew }
    DIM_MAGNITUDE_CLASS { int mag_class_key PK
        text class_name
        real min_mag
        real max_mag }
    DIM_SOURCE { int source_key PK
        text network
        text event_type
        text mag_type
        text review_status }
    DIM_WEATHER { int weather_key PK "WMO code, -1 unknown"
        text description
        text severity }
```

## Derived measure: `compound_alert`

| Level | Rule |
|---|---|
| `HIGH` | magnitude ≥ 5 **and** (severe weather code **or** gusts ≥ 70 km/h **or** precipitation ≥ 10 mm) |
| `ELEVATED` | magnitude ≥ 6, **or** magnitude ≥ 4 and (non-calm weather **or** gusts ≥ 50 km/h **or** precipitation ≥ 2 mm) |
| `NORMAL` | everything else |

Rationale: heavy rain, snow or storm winds hinder rescue and raise landslide risk after a quake.

## Example queries

```sql
-- Events per region and magnitude class
SELECT l.region, m.class_name, COUNT(*) AS n, ROUND(AVG(f.wind_gusts_kmh),1) AS avg_gust
FROM fact_earthquake f
JOIN dim_location l USING (location_key) JOIN dim_magnitude_class m USING (mag_class_key)
GROUP BY 1, 2 ORDER BY n DESC;

-- Compound alerts with weather description
SELECT f.event_time_utc, l.region, f.magnitude, w.description, f.wind_gusts_kmh, f.compound_alert
FROM fact_earthquake f JOIN dim_location l USING (location_key) JOIN dim_weather w USING (weather_key)
WHERE f.compound_alert <> 'NORMAL' ORDER BY f.magnitude DESC;
```
