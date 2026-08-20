#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from siraj_processing import build_all


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--full",
        action="store_true",
        help="also write separate *-full.parquet archival files",
    )
    args = parser.parse_args()
    manifest = build_all(full=args.full)
    print(
        json.dumps(
            {
                name: {
                    "rows": record["rows"],
                    "partitions": sorted(
                        key
                        for key in record["partitions"]
                        if key != "schema"
                    ),
                }
                for name, record in manifest["datasets"].items()
            },
            indent=2,
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
