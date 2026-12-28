"""
transform_star.py - Build the star schema (sql/create_star_schema.sql + sql/transform_star.sql)
from the normalized tables created by load_raw.py.

    python src/transform_star.py [--db data/quake.db]
"""
from __future__ import annotations

import argparse
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def region_of(place: str | None) -> str:
    """'47 km NNE of Chamba, India' -> 'India'; 'Mid-Atlantic Ridge' stays as is."""
    if not place:
        return "Unknown"
    return place.rsplit(",", 1)[-1].strip() if "," in place else place.strip()


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--db", type=Path, default=ROOT / "data" / "quake.db")
    args = ap.parse_args(argv)
    con = sqlite3.connect(args.db)
    con.create_function("region_of", 1, region_of, deterministic=True)
    with con:
        con.executescript((ROOT / "sql" / "create_star_schema.sql").read_text(encoding="utf-8"))
        con.executescript((ROOT / "sql" / "transform_star.sql").read_text(encoding="utf-8"))
    for t in ("dim_date", "dim_location", "dim_source", "dim_weather", "fact_earthquake"):
        print(f"{t:18s} {con.execute(f'SELECT COUNT(*) FROM {t}').fetchone()[0]:>6} rows")
    con.close()


if __name__ == "__main__":
    main()
