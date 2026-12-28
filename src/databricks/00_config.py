# Databricks notebook source
# MAGIC %md
# MAGIC # 00 - Config (shared by the Bronze / Silver / Gold notebooks)
# MAGIC Medallion pipeline: **landing zone (JSON) -> Bronze (raw Delta) -> Silver (clean, deduped Delta) -> Gold (star schema Delta)**.
# MAGIC
# MAGIC Upload `landing_zone/earthquakes/*.geojson` and `landing_zone/weather/*.json` (produced by `src/ingest.py`)
# MAGIC to the Unity Catalog Volume below (or any DBFS path) before running.

# COMMAND ----------

dbutils.widgets.text("catalog", "main")
dbutils.widgets.text("schema", "quake")
dbutils.widgets.text("landing_path", "/Volumes/main/quake/landing_zone")

CATALOG = dbutils.widgets.get("catalog")
SCHEMA = dbutils.widgets.get("schema")
LANDING = dbutils.widgets.get("landing_path").rstrip("/")
CHECKPOINTS = f"{LANDING}/_checkpoints"

# Hive-metastore workspaces (no Unity Catalog): set catalog widget to "hive_metastore".
spark.sql(f"CREATE SCHEMA IF NOT EXISTS {CATALOG}.{SCHEMA}")
spark.sql(f"USE {CATALOG}.{SCHEMA}")

def tbl(name: str) -> str:
    return f"{CATALOG}.{SCHEMA}.{name}"

print(f"Using {CATALOG}.{SCHEMA}; landing zone = {LANDING}")
