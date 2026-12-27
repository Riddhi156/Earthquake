# Databricks notebook source
# MAGIC %md
# MAGIC # 03 - Gold: star schema (Delta)
# MAGIC Grain of `fact_earthquake`: one row per earthquake event + the latest weather observation at its epicentre.
# MAGIC Dimensions: `dim_date`, `dim_hour`, `dim_location`, `dim_magnitude_class`, `dim_source`, `dim_weather`.
# MAGIC Plus two business-ready aggregates: `gold_daily_region_summary`, `gold_compound_alerts`.
# MAGIC Mirrors `sql/create_star_schema.sql` + `sql/transform_star.sql` (the local SQLite version).

# COMMAND ----------
# MAGIC %run ./00_config

# COMMAND ----------
from pyspark.sql import Window, functions as F

eq = spark.table(tbl("silver_earthquakes"))
wx_all = spark.table(tbl("silver_weather"))


def save(df, name):
    df.write.format("delta").mode("overwrite").option("overwriteSchema", "true").saveAsTable(tbl(name))
    print(name, df.count())


# ---- Dimensions -------------------------------------------------------
dim_date = (
    eq.select(F.to_date("event_time").alias("full_date")).distinct()
    .select(
        F.date_format("full_date", "yyyyMMdd").cast("int").alias("date_key"), "full_date",
        F.year("full_date").alias("year"), F.quarter("full_date").alias("quarter"),
        F.month("full_date").alias("month"), F.date_format("full_date", "MMMM").alias("month_name"),
        F.dayofmonth("full_date").alias("day"), F.date_format("full_date", "EEEE").alias("day_of_week"),
        F.dayofweek("full_date").isin(1, 7).cast("int").alias("is_weekend"),
    )
)
save(dim_date, "dim_date")

hours = spark.range(24).select(F.col("id").cast("int").alias("hour_key"))
save(hours.withColumn("part_of_day", F.when(F.col("hour_key") < 6, "Night").when(F.col("hour_key") < 12, "Morning")
                      .when(F.col("hour_key") < 18, "Afternoon").otherwise("Evening")), "dim_hour")

mag_classes = spark.createDataFrame(
    [(1, "Micro", -10.0, 2.0), (2, "Minor", 2.0, 4.0), (3, "Light", 4.0, 5.0), (4, "Moderate", 5.0, 6.0),
     (5, "Strong", 6.0, 7.0), (6, "Major", 7.0, 8.0), (7, "Great", 8.0, 100.0)],
    "mag_class_key int, class_name string, min_mag double, max_mag double")
save(mag_classes, "dim_magnitude_class")

elev = wx_all.groupBy("event_id").agg(F.max("elevation_m").alias("elevation_m"))
dim_location = (
    eq.join(elev, "event_id", "left")
    .withColumn("region", F.trim(F.element_at(F.split("place", ","), -1)))
    .groupBy("latitude", "longitude")
    .agg(F.first("region").alias("region"), F.max("elevation_m").alias("elevation_m"))
    .withColumn("region", F.coalesce("region", F.lit("Unknown")))
    .withColumn("hemisphere_ns", F.when(F.col("latitude") >= 0, "Northern").otherwise("Southern"))
    .withColumn("hemisphere_ew", F.when(F.col("longitude") >= 0, "Eastern").otherwise("Western"))
    .withColumn("location_key", F.xxhash64("latitude", "longitude"))
)
save(dim_location, "dim_location")

dim_source = (
    eq.select("network", "event_type", F.coalesce("mag_type", F.lit("unknown")).alias("mag_type"), "review_status")
    .distinct().withColumn("source_key", F.xxhash64("network", "event_type", "mag_type", "review_status"))
)
save(dim_source, "dim_source")

WMO = [(0, "Clear sky", "calm"), (1, "Mainly clear", "calm"), (2, "Partly cloudy", "calm"), (3, "Overcast", "calm"),
       (45, "Fog", "moderate"), (48, "Rime fog", "moderate"), (51, "Light drizzle", "calm"),
       (53, "Moderate drizzle", "calm"), (55, "Dense drizzle", "moderate"), (61, "Slight rain", "calm"),
       (63, "Moderate rain", "moderate"), (65, "Heavy rain", "severe"), (71, "Slight snow", "moderate"),
       (73, "Moderate snow", "moderate"), (75, "Heavy snow", "severe"), (80, "Slight rain showers", "calm"),
       (81, "Moderate rain showers", "moderate"), (82, "Violent rain showers", "severe"),
       (85, "Slight snow showers", "moderate"), (86, "Heavy snow showers", "severe"),
       (95, "Thunderstorm", "severe"), (96, "Thunderstorm with hail", "severe"),
       (99, "Thunderstorm with heavy hail", "severe"), (-1, "Unknown / not available", "calm")]
dim_weather = spark.createDataFrame(WMO, "weather_key int, description string, severity string")
save(dim_weather, "dim_weather")

# ---- Fact -------------------------------------------------------------
latest_wx = (
    wx_all.withColumn("_rn", F.row_number().over(Window.partitionBy("event_id").orderBy(F.col("observed_time").desc())))
    .filter("_rn = 1").drop("_rn")
)
mc = spark.table(tbl("dim_magnitude_class")).alias("mc")
sev = spark.table(tbl("dim_weather")).select("weather_key", "severity")

fact = (
    eq.alias("e")
    .join(latest_wx.alias("w"), "event_id", "left")
    .join(mc, (F.col("e.magnitude") >= F.col("mc.min_mag")) & (F.col("e.magnitude") < F.col("mc.max_mag")))
    .withColumn("weather_key", F.coalesce(F.col("weather_code"), F.lit(-1)))
    .join(sev, "weather_key", "left")
    .withColumn("mag_type_n", F.coalesce("mag_type", F.lit("unknown")))
    .withColumn("source_key", F.xxhash64("network", "event_type", "mag_type_n", "review_status"))
    .withColumn("location_key", F.xxhash64("latitude", "longitude"))
    .withColumn("date_key", F.date_format("event_time", "yyyyMMdd").cast("int"))
    .withColumn("hour_key", F.hour("event_time"))
    .withColumn(
        "compound_alert",
        F.when((F.col("magnitude") >= 5) & ((F.col("severity") == "severe") | (F.col("wind_gusts_kmh") >= 70)
                                            | (F.col("precipitation_mm") >= 10)), "HIGH")
        .when((F.col("magnitude") >= 6) | ((F.col("magnitude") >= 4) & ((F.col("severity") != "calm")
              | (F.col("wind_gusts_kmh") >= 50) | (F.col("precipitation_mm") >= 2))), "ELEVATED")
        .otherwise("NORMAL"),
    )
    .select(
        "event_id", "date_key", "hour_key", "location_key", "mag_class_key", "source_key", "weather_key",
        "magnitude", "depth_km", "significance", "felt_reports", "tsunami_flag",
        "temperature_c", "humidity_pct", "precipitation_mm", "wind_speed_kmh", "wind_gusts_kmh", "pressure_hpa",
        "compound_alert", F.col("event_time").alias("event_time_utc"),
    )
)
save(fact, "fact_earthquake")

# ---- Gold aggregates (BI-ready) ---------------------------------------
f, dl, dd = (spark.table(tbl(t)) for t in ("fact_earthquake", "dim_location", "dim_date"))
daily = (
    f.join(dl, "location_key").join(dd, "date_key")
    .groupBy("full_date", "region")
    .agg(F.count("*").alias("quake_count"), F.round(F.avg("magnitude"), 2).alias("avg_magnitude"),
         F.max("magnitude").alias("max_magnitude"), F.round(F.avg("temperature_c"), 1).alias("avg_temp_c"),
         F.round(F.max("wind_gusts_kmh"), 1).alias("max_gust_kmh"), F.round(F.sum("precipitation_mm"), 1).alias("total_precip_mm"))
)
save(daily, "gold_daily_region_summary")

alerts = (
    f.filter("compound_alert IN ('HIGH','ELEVATED')").join(dl, "location_key")
    .join(spark.table(tbl("dim_weather")), "weather_key")
    .select("event_id", "event_time_utc", "region", "latitude", "longitude", "magnitude", "depth_km",
            "compound_alert", "description", "temperature_c", "wind_gusts_kmh", "precipitation_mm")
)
save(alerts, "gold_compound_alerts")

# COMMAND ----------
display(spark.table(tbl("gold_compound_alerts")).orderBy(F.col("magnitude").desc()))
