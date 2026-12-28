# Deduplication Strategy

Recurring runs of `ingest.py` overlap in time (a 24h window run hourly returns the same events repeatedly), and USGS
**revises** events after the fact (magnitude, location, `automatic` -> `reviewed`). Three layers handle this.

| Level | Natural key | Rule | Where |
|---|---|---|---|
| **File** | `sha256(file bytes)` | An identical file is never loaded twice (`source_files.sha256 UNIQUE`). Safe to re-run the loader. | `load_raw.py` |
| **Earthquake event** | `event_id` (USGS `id`) | *Upsert on the newest revision.* Insert when new; update only if incoming `updated` **>** stored `updated_time_utc`; equal or older revisions are ignored. | `load_raw.py`, Silver `MERGE` |
| **Revision history** | (`event_id`, `updated_time_utc`) | Every distinct revision is appended to `earthquake_revisions` (PK prevents duplicates) so changes stay auditable. | `earthquake_revisions` |
| **Weather** | (`event_id`, `observed_time_utc`) | `UNIQUE` constraint + `INSERT OR IGNORE`. A new fetch with a new observation time adds a row; a repeat adds nothing. The star schema uses the *latest* observation per event. | `weather_observations` |

## Why `updated`, not `time`?
`time` (origin time) never changes for an event, so it cannot tell a stale copy from a corrected one. `updated`
increases monotonically with each USGS revision, which makes "newest wins" deterministic and idempotent.

## Edge cases
* **Out-of-order files** - files are loaded oldest first, and the `updated` comparison makes order irrelevant anyway.
* **Duplicates within one file** - Databricks Silver first keeps one row per `event_id` (`row_number() over (partition by event_id order by updated_time desc)`) before merging.
* **Merged/deleted events** - USGS can retire an id (it appears in `ids`/`sources`). Such events remain with their last known state; a future enhancement is to query USGS for `status=deleted`.
* **Invalid rows** (null magnitude/time, out-of-range coordinates) - skipped locally; written to `silver_rejects` on Databricks.

## Verify
```powershell
python src/load_raw.py   # run twice: second run reports "skip (already loaded)" and 0 inserts
```
