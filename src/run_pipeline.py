"""run_pipeline.py - ingest -> load (3NF) -> transform (star schema), end to end, locally.

    python src/run_pipeline.py [--hours 24 --min-magnitude 2.5]
Extra arguments are forwarded to ingest.py.
"""
import subprocess
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parent

if __name__ == "__main__":
    steps = [["ingest.py", *sys.argv[1:]], ["load_raw.py"], ["transform_star.py"]]
    for step in steps:
        print(f"\n=== {step[0]} ===", flush=True)
        subprocess.run([sys.executable, str(SRC / step[0]), *step[1:]], check=True)
