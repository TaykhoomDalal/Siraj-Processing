#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from release import build_release


def summarize(manifest: dict) -> dict:
    return {
        name: {
            "rows": record["rows"],
            "partitions": sorted(record["partitions"]),
        }
        for name, record in manifest["outputs"]["datasets"].items()
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--full",
        action="store_true",
        help="also write separate *-full.parquet archival files",
    )
    mode.add_argument(
        "--curated-only",
        action="store_true",
        help="write only the curated Parquets and leave existing full files",
    )
    args = parser.parse_args()
    manifest = build_release(full=args.full)
    print(
        json.dumps(
            summarize(manifest),
            indent=2,
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
