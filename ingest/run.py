"""
Run the full pipeline: fetch → parse.

Usage:
  python ingest/run.py           # full run, all sources
  python ingest/run.py --id usgs_lithium_summary  # single source
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from ingest.fetcher import run as fetch_run
from ingest.parser  import run as parse_run


def main():
    parser = argparse.ArgumentParser(description="Full ingest pipeline: fetch + parse")
    parser.add_argument("--id", help="Run a single source by id", default=None)
    args = parser.parse_args()

    print("\n── FETCH ────────────────────────────────────────────────────────────────")
    fetch_run(filter_id=args.id)

    print("\n── PARSE ────────────────────────────────────────────────────────────────")
    parse_run(filter_id=args.id)

    print("\n── DONE ─────────────────────────────────────────────────────────────────")


if __name__ == "__main__":
    main()
