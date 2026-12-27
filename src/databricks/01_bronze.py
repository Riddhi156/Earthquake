# Databricks notebook source
# MAGIC %md
# MAGIC # 01 - Bronze: raw, append-only Delta tables
# MAGIC * Incremental file discovery with **Auto Loader** (`cloudFiles`) - each landing file is processed exactly once.
# MAGIC * One row per GeoJSON feature / per weather location. The payload is kept **as a raw JSON string** so schema
# MAGIC   changes upstream never break ingestion; parsing happens in Silver.
# MAGIC * Lineage columns: `_source_file`, `_ingested_at`.

# COMMAND ----------
# MAGIC %run ./00_config

# COMMAND ----------
from pyspark.sql import functions as F


def ingest_bronze(subdir: str, glob: str, array_col: str, target: str):
    raw = (
        spark.readStream.format("cloudFiles")
        .option("cloudFiles.format", "json")
        .option("multiLine", "true")
        .option("cloudFiles.schemaLocation", f"{CHECKPOINTS}/{target}_schema")
        .option("cloudFiles.inferColumnTypes", "false")
        .option("pathGlobFilter", glob)
        .load(f"{LANDING}/{subdir}")
    )
    bronze = (
        raw.select(F.explode(F.col(array_col)).alias("item"), F.col("_metadata.file_path").alias("_source_file"))
        .select(
            F.to_json("item").alias("raw_json"),
            "_source_file",
            F.current_timestamp().alias("_ingested_at"),
        )
    )
    (
        bronze.writeStream.format("delta")
        .option("checkpointLocation", f"{CHECKPOINTS}/{target}")
        .trigger(availableNow=True)  # process everything new, then stop (batch-style, job friendly)
        .toTable(tbl(target))
        .awaitTermination()
    )
    print(target, "rows:", spark.table(tbl(target)).count())


ingest_bronze("earthquakes", "*.geojson", "features", "bronze_earthquakes")
ingest_bronze("weather", "*.json", "results", "bronze_weather")

# COMMAND ----------
display(spark.table(tbl("bronze_earthquakes")).limit(5))
