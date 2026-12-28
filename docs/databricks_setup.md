# Running the pipeline on Databricks

Medallion architecture on Delta Lake with PySpark:

```
landing_zone/*.geojson|json ──▶ BRONZE (raw JSON strings, append-only, Auto Loader)
                              ──▶ SILVER (typed, validated, deduped via MERGE; rejects table)
                              ──▶ GOLD   (star schema + aggregates)
```

| Layer | Notebook | Tables (Delta) |
|---|---|---|
| Config | `src/databricks/00_config.py` | – (widgets: catalog, schema, landing_path) |
| Bronze | `01_bronze.py` | `bronze_earthquakes`, `bronze_weather` |
| Silver | `02_silver.py` | `silver_earthquakes`, `silver_weather`, `silver_rejects` |
| Gold | `03_gold.py` | `dim_date`, `dim_hour`, `dim_location`, `dim_magnitude_class`, `dim_source`, `dim_weather`, `fact_earthquake`, `gold_daily_region_summary`, `gold_compound_alerts` |

## Steps
1. **Workspace** - Databricks Free Edition / trial works. A Unity Catalog Volume is recommended
   (Catalog ▸ `main` ▸ `quake` ▸ *Create Volume* `landing_zone`). On a non-UC workspace use catalog `hive_metastore`
   and a DBFS path.
2. **Import notebooks** - Workspace ▸ Import ▸ upload the `.py` files from `src/databricks/` (they are in Databricks
   source format, so they open as notebooks).
3. **Upload data** - run `python src/ingest.py` locally, then upload to the Volume:
   `earthquakes/*.geojson` -> `/Volumes/main/quake/landing_zone/earthquakes/` and
   `weather/*.json` -> `/Volumes/main/quake/landing_zone/weather/`.
   (Alternatively run `ingest.py` inside a Databricks job with `--landing-zone /Volumes/main/quake/landing_zone`.)
4. **Run** - attach to serverless / any cluster and run 01 -> 02 -> 03, or create a Workflow from
   `src/databricks/job_definition.json` (replace `<WORKSPACE_PATH>`).
5. **Query** - e.g. `SELECT * FROM main.quake.gold_compound_alerts ORDER BY magnitude DESC`.

## Notes
* Bronze uses `trigger(availableNow=True)`: each run processes only new files and stops (checkpointed), so re-running
  never duplicates Bronze rows. Silver `MERGE` makes that layer idempotent too.
* Gold tables are fully rebuilt on each run (small data). For large data switch the fact load to a `MERGE` on `event_id`.
* These notebooks have not been executed in this repository's CI; the same logic is exercised locally by the
  SQLite implementation (`sql/transform_star.sql`).
