# Earthquake & Weather Alerts - Data Pipeline

Live earthquakes from the **USGS API** enriched with current weather at each epicentre from **Open-Meteo**,
processed through a **Medallion (Bronze / Silver / Gold)** pipeline on **Databricks** (PySpark + Delta Lake),
modelled as a **3NF** schema and a **star schema**, and served by a **Python (Streamlit)** dashboard.

```
USGS API ─┐                                   ┌─ 3NF SQLite (local)  ─▶ star schema ─▶ Streamlit dashboard
          ├─ ingest.py ─▶ landing_zone/ ──────┤
Open-Meteo┘   (retry+backoff)  raw JSON       └─ Databricks: Bronze ▶ Silver ▶ Gold (Delta)
```

## Repository layout
```
api/index.py         Flask API (Vercel serverless function)
public/index.html    web dashboard served by Vercel (Leaflet map)
vercel.json          Vercel config
src/                 ingest.py, load_raw.py, transform_star.py, run_pipeline.py, app.py (local Streamlit)
src/databricks/      PySpark notebooks: 00_config, 01_bronze, 02_silver, 03_gold, job_definition.json
sql/                 create_tables.sql (3NF), create_star_schema.sql, transform_star.sql
docs/                er_diagram.md, star_schema.md, dedup_strategy.md, databricks_setup.md
landing_zone/        raw API responses (sample files included)
requirements.txt       runtime deps (what Vercel installs)
requirements-local.txt adds Streamlit/pandas/plotly for the local dashboard
legacy/             previous Flask/React multi-hazard app (kept for reference, not part of the pipeline)
```

## Quick start (local)
```powershell
pip install -r requirements-local.txt
python src/run_pipeline.py --hours 48 --min-magnitude 4   # ingest -> load 3NF -> build star schema
streamlit run src/app.py                                   # dashboard (also has a "Fetch latest data" button)
```
Individual steps: `python src/ingest.py`, `python src/load_raw.py`, `python src/transform_star.py`.
The database is created at `data/quake.db` (git-ignored).

## Components
| Requirement | Where |
|---|---|
| API ingestion, retries, exponential backoff + jitter, `Retry-After`, raw JSON to landing zone | [`src/ingest.py`](src/ingest.py) |
| Sample ingested JSON | [`landing_zone/`](landing_zone) |
| ER diagram (3NF) | [`docs/er_diagram.md`](docs/er_diagram.md) |
| `create_tables.sql` | [`sql/create_tables.sql`](sql/create_tables.sql) |
| Load raw JSON into tables | [`src/load_raw.py`](src/load_raw.py) |
| Deduplication strategy | [`docs/dedup_strategy.md`](docs/dedup_strategy.md) |
| Star schema diagram | [`docs/star_schema.md`](docs/star_schema.md) |
| Transformation scripts | [`sql/transform_star.sql`](sql/transform_star.sql), [`src/transform_star.py`](src/transform_star.py) |
| Databricks Medallion pipeline (PySpark, Delta) | [`src/databricks/`](src/databricks), [`docs/databricks_setup.md`](docs/databricks_setup.md) |
| Python frontend | [`src/app.py`](src/app.py) |

## Data sources
* **USGS Earthquake Catalog** - `https://earthquake.usgs.gov/fdsnws/event/1/query` (GeoJSON, public domain)
* **Open-Meteo Forecast API** - `https://api.open-meteo.com/v1/forecast` (`current` conditions; free, non-commercial use, CC BY 4.0)

## Key design decisions
* **Landing zone is immutable** - files are written atomically with a UTC timestamp and never edited; all downstream layers are rebuildable from it.
* **Weather is a snapshot at ingestion time**, so it describes conditions near the epicentre *when the pipeline ran* (best for live alerting). Open-Meteo's archive API would be needed for weather at the exact event time.
* **Compound alert** (`HIGH`/`ELEVATED`/`NORMAL`) combines magnitude with weather severity - rules in [`docs/star_schema.md`](docs/star_schema.md).

## Deploy on Vercel
The Streamlit app needs a long-running server, so Vercel hosts a lighter equivalent instead: a static dashboard
(`public/index.html`) backed by a Flask serverless API (`api/index.py`) that reuses the same ingest / load / star-schema code.

```powershell
npm i -g vercel
vercel login
vercel --prod        # run from the repo root; framework preset: Other
```
or import the GitHub repo in the Vercel dashboard (no build command, no output directory needed).

* On a cold start the API builds a SQLite DB in `/tmp` from the sample files in `landing_zone/`.
* The **Fetch live data** button calls `POST /api/refresh`, which pulls fresh USGS + Open-Meteo data and rebuilds the DB.
* Vercel instances are ephemeral and the filesystem is read-only apart from `/tmp`, so fetched data is **not persisted** between
  cold starts. For durable storage use the Databricks pipeline (or point the API at a hosted database).
* Test locally: `vercel dev`.
