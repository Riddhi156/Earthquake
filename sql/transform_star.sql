-- =====================================================================
-- transform_star.sql - Populate the star schema from the normalized 3NF tables.
-- Full rebuild, idempotent. Requires the Python-registered function region_of(place)
-- (src/transform_star.py).  Run create_star_schema.sql first.
-- =====================================================================

INSERT INTO dim_hour
WITH RECURSIVE h(n) AS (SELECT 0 UNION ALL SELECT n + 1 FROM h WHERE n < 23)
SELECT n, CASE WHEN n < 6 THEN 'Night' WHEN n < 12 THEN 'Morning'
               WHEN n < 18 THEN 'Afternoon' ELSE 'Evening' END FROM h;

INSERT INTO dim_magnitude_class VALUES
 (1,'Micro',-10,2),(2,'Minor',2,4),(3,'Light',4,5),(4,'Moderate',5,6),
 (5,'Strong',6,7),(6,'Major',7,8),(7,'Great',8,100);

INSERT INTO dim_date
SELECT DISTINCT
    CAST(strftime('%Y%m%d', event_time_utc) AS INTEGER),
    date(event_time_utc),
    CAST(strftime('%Y', event_time_utc) AS INTEGER),
    (CAST(strftime('%m', event_time_utc) AS INTEGER) + 2) / 3,
    CAST(strftime('%m', event_time_utc) AS INTEGER),
    CASE strftime('%m', event_time_utc)
        WHEN '01' THEN 'January' WHEN '02' THEN 'February' WHEN '03' THEN 'March'
        WHEN '04' THEN 'April'   WHEN '05' THEN 'May'      WHEN '06' THEN 'June'
        WHEN '07' THEN 'July'    WHEN '08' THEN 'August'   WHEN '09' THEN 'September'
        WHEN '10' THEN 'October' WHEN '11' THEN 'November' ELSE 'December' END,
    CAST(strftime('%d', event_time_utc) AS INTEGER),
    CASE strftime('%w', event_time_utc)
        WHEN '0' THEN 'Sunday' WHEN '1' THEN 'Monday' WHEN '2' THEN 'Tuesday' WHEN '3' THEN 'Wednesday'
        WHEN '4' THEN 'Thursday' WHEN '5' THEN 'Friday' ELSE 'Saturday' END,
    CASE WHEN strftime('%w', event_time_utc) IN ('0','6') THEN 1 ELSE 0 END
FROM earthquakes;

INSERT INTO dim_location
SELECT l.location_id, l.latitude, l.longitude, l.elevation_m,
       COALESCE((SELECT region_of(e.place) FROM earthquakes e WHERE e.location_id = l.location_id LIMIT 1), 'Unknown'),
       CASE WHEN l.latitude  >= 0 THEN 'Northern' ELSE 'Southern' END,
       CASE WHEN l.longitude >= 0 THEN 'Eastern'  ELSE 'Western'  END
FROM locations l;

INSERT INTO dim_source (network, event_type, mag_type, review_status)
SELECT DISTINCT n.net_code, et.event_type, COALESCE(mt.mag_type, 'unknown'), rs.status
FROM earthquakes e
JOIN networks n         ON n.network_id = e.network_id
JOIN event_types et     ON et.event_type_id = e.event_type_id
JOIN review_statuses rs ON rs.status_id = e.status_id
LEFT JOIN magnitude_types mt ON mt.mag_type_id = e.mag_type_id;

INSERT INTO dim_weather SELECT weather_code, description, severity FROM weather_codes;
INSERT INTO dim_weather VALUES (-1, 'Unknown / not available', 'calm');

-- Fact: latest weather observation per event joined to the latest earthquake revision.
INSERT INTO fact_earthquake
SELECT
    e.event_id,
    CAST(strftime('%Y%m%d', e.event_time_utc) AS INTEGER),
    CAST(strftime('%H', e.event_time_utc) AS INTEGER),
    e.location_id,
    mc.mag_class_key,
    ds.source_key,
    COALESCE(w.weather_code, -1),
    e.magnitude, e.depth_km, e.significance, e.felt_reports, e.tsunami_flag,
    w.temperature_c, w.humidity_pct, w.precipitation_mm, w.wind_speed_kmh, w.wind_gusts_kmh, w.pressure_hpa,
    CASE
        WHEN e.magnitude >= 5 AND (wc.severity = 'severe' OR w.wind_gusts_kmh >= 70 OR w.precipitation_mm >= 10) THEN 'HIGH'
        WHEN e.magnitude >= 6
          OR (e.magnitude >= 4 AND (wc.severity <> 'calm' OR w.wind_gusts_kmh >= 50 OR w.precipitation_mm >= 2)) THEN 'ELEVATED'
        ELSE 'NORMAL' END,
    e.event_time_utc
FROM earthquakes e
JOIN dim_magnitude_class mc ON e.magnitude >= mc.min_mag AND e.magnitude < mc.max_mag
JOIN networks n         ON n.network_id = e.network_id
JOIN event_types et     ON et.event_type_id = e.event_type_id
JOIN review_statuses rs ON rs.status_id = e.status_id
LEFT JOIN magnitude_types mt ON mt.mag_type_id = e.mag_type_id
JOIN dim_source ds ON ds.network = n.net_code AND ds.event_type = et.event_type
                  AND ds.mag_type = COALESCE(mt.mag_type, 'unknown') AND ds.review_status = rs.status
LEFT JOIN weather_observations w ON w.observation_id =
      (SELECT observation_id FROM weather_observations x WHERE x.event_id = e.event_id
       ORDER BY observed_time_utc DESC LIMIT 1)
LEFT JOIN weather_codes wc ON wc.weather_code = w.weather_code;
