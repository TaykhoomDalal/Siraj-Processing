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
        help="atomically publish curated Parquets and remove full files",
    )
    parser.add_argument(
        "--candidate-manifest",
        type=Path,
        help=(
            "reviewed-refresh mode only: validate and publish against this "
            "explicit candidate instead of HEAD:manifest.json"
        ),
    )
    args = parser.parse_args()
    manifest = build_release(
        full=args.full,
        candidate_manifest=args.candidate_manifest,
        remove_full=args.curated_only,
    )
    print(
        json.dumps(
            summarize(manifest),
            indent=2,
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
