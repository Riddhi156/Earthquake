# Databricks notebook source
# MAGIC %md
# MAGIC # 02 - Silver: parsed, validated, de-duplicated Delta tables
# MAGIC * Parse the Bronze JSON strings with an explicit schema (nested GeoJSON -> flat columns).
# MAGIC * Data quality: invalid rows go to `silver_rejects`, never silently dropped.
# MAGIC * **Dedup strategy** (same as `docs/dedup_strategy.md`):
# MAGIC   1. within a batch keep the row with the latest `updated_time` per `event_id` (window + row_number);
# MAGIC   2. `MERGE` into Silver - update only when the incoming `updated_time` is newer, insert when new.
# MAGIC   3. weather is keyed on (`event_id`, `observed_time`); duplicates are ignored.

# COMMAND ----------
# MAGIC %run ./00_config

# COMMAND ----------
from delta.tables import DeltaTable
from pyspark.sql import Window, functions as F
from pyspark.sql.types import (ArrayType, DoubleType, LongType, StringType, StructField, StructType)

quake_schema = StructType([
    StructField("id", StringType()),
    StructField("properties", StructType([
        StructField("mag", DoubleType()), StructField("place", StringType()),
        StructField("time", LongType()), StructField("updated", LongType()),
        StructField("felt", LongType()), StructField("cdi", DoubleType()), StructField("mmi", DoubleType()),
        StructField("alert", StringType()), StructField("status", StringType()),
        StructField("tsunami", LongType()), StructField("sig", LongType()),
        StructField("net", StringType()), StructField("nst", LongType()), StructField("gap", DoubleType()),
        StructField("rms", DoubleType()), StructField("magType", StringType()), StructField("type", StringType()),
        StructField("detail", StringType()),
    ])),
    StructField("geometry", StructType([StructField("coordinates", ArrayType(DoubleType()))])),
])

weather_schema = StructType([
    StructField("usgs_event_id", StringType()),
    StructField("elevation", DoubleType()),
    StructField("current", StructType([
        StructField("time", StringType()),
        StructField("temperature_2m", DoubleType()), StructField("apparent_temperature", DoubleType()),
        StructField("relative_humidity_2m", DoubleType()), StructField("precipitation", DoubleType()),
        StructField("cloud_cover", DoubleType()), StructField("pressure_msl", DoubleType()),
        StructField("wind_speed_10m", DoubleType()), StructField("wind_gusts_10m", DoubleType()),
        StructField("wind_direction_10m", DoubleType()), StructField("weather_code", LongType()),
    ])),
])

# COMMAND ----------
# ---------------------------- Earthquakes ----------------------------
parsed = (
    spark.table(tbl("bronze_earthquakes"))
    .select(F.from_json("raw_json", quake_schema).alias("f"), "_source_file")
    .select(
        F.col("f.id").alias("event_id"),
        F.col("f.properties.mag").alias("magnitude"),
        F.col("f.geometry.coordinates")[0].alias("longitude"),
        F.col("f.geometry.coordinates")[1].alias("latitude"),
        F.col("f.geometry.coordinates")[2].alias("depth_km"),
        F.col("f.properties.place").alias("place"),
        (F.col("f.properties.time") / 1000).cast("timestamp").alias("event_time"),
        (F.col("f.properties.updated") / 1000).cast("timestamp").alias("updated_time"),
        F.col("f.properties.magType").alias("mag_type"),
        F.col("f.properties.type").alias("event_type"),
        F.col("f.properties.net").alias("network"),
        F.col("f.properties.status").alias("review_status"),
        F.col("f.properties.sig").alias("significance"),
        F.col("f.properties.felt").alias("felt_reports"),
        F.col("f.properties.cdi").alias("cdi"), F.col("f.properties.mmi").alias("mmi"),
        F.col("f.properties.alert").alias("alert_level"),
        F.coalesce(F.col("f.properties.tsunami"), F.lit(0)).cast("int").alias("tsunami_flag"),
        F.col("f.properties.nst").alias("station_count"), F.col("f.properties.gap").alias("azimuthal_gap"),
        F.col("f.properties.rms").alias("rms"), F.col("f.properties.detail").alias("detail_url"),
        "_source_file",
    )
)

is_valid = (
    F.col("event_id").isNotNull() & F.col("magnitude").isNotNull() & F.col("event_time").isNotNull()
    & F.col("latitude").between(-90, 90) & F.col("longitude").between(-180, 180)
)
good, bad = parsed.filter(is_valid), parsed.filter(~is_valid)

(bad.withColumn("_rejected_at", F.current_timestamp()).write.format("delta").mode("append")
    .option("mergeSchema", "true").saveAsTable(tbl("silver_rejects")))

# 1) dedup inside the batch: newest revision per event wins
w = Window.partitionBy("event_id").orderBy(F.col("updated_time").desc_nulls_last())
latest = (good.withColumn("_rn", F.row_number().over(w)).filter("_rn = 1").drop("_rn")
          .withColumn("_silver_loaded_at", F.current_timestamp()))

# 2) MERGE into silver: update only newer revisions
if not spark.catalog.tableExists(tbl("silver_earthquakes")):
    latest.limit(0).write.format("delta").saveAsTable(tbl("silver_earthquakes"))

(DeltaTable.forName(spark, tbl("silver_earthquakes")).alias("t")
    .merge(latest.alias("s"), "t.event_id = s.event_id")
    .whenMatchedUpdateAll(condition="s.updated_time > t.updated_time")
    .whenNotMatchedInsertAll()
    .execute())

# ---------------------------- Weather ----------------------------
wx = (
    spark.table(tbl("bronze_weather"))
    .select(F.from_json("raw_json", weather_schema).alias("w"))
    .select(
        F.col("w.usgs_event_id").alias("event_id"),
        F.to_timestamp("w.current.time").alias("observed_time"),
        F.col("w.elevation").alias("elevation_m"),
        F.col("w.current.temperature_2m").alias("temperature_c"),
        F.col("w.current.apparent_temperature").alias("apparent_temp_c"),
        F.col("w.current.relative_humidity_2m").alias("humidity_pct"),
        F.col("w.current.precipitation").alias("precipitation_mm"),
        F.col("w.current.cloud_cover").alias("cloud_cover_pct"),
        F.col("w.current.pressure_msl").alias("pressure_hpa"),
        F.col("w.current.wind_speed_10m").alias("wind_speed_kmh"),
        F.col("w.current.wind_gusts_10m").alias("wind_gusts_kmh"),
        F.col("w.current.wind_direction_10m").alias("wind_direction_deg"),
        F.col("w.current.weather_code").cast("int").alias("weather_code"),
    )
    .filter("event_id IS NOT NULL AND observed_time IS NOT NULL")
    .dropDuplicates(["event_id", "observed_time"])
)

if not spark.catalog.tableExists(tbl("silver_weather")):
    wx.limit(0).write.format("delta").saveAsTable(tbl("silver_weather"))

(DeltaTable.forName(spark, tbl("silver_weather")).alias("t")
    .merge(wx.alias("s"), "t.event_id = s.event_id AND t.observed_time = s.observed_time")
    .whenNotMatchedInsertAll()
    .execute())

# COMMAND ----------
for t in ("silver_earthquakes", "silver_weather", "silver_rejects"):
    print(t, spark.table(tbl(t)).count())
