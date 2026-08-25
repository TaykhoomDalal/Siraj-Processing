#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from process import summarize
from release import build_candidate_manifest


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--candidate-manifest",
        type=Path,
        required=True,
        help=(
            "write the reviewed refresh candidate here; manifest.json and "
            "published Parquets are not modified"
        ),
    )
    parser.add_argument(
        "--source-manifest",
        type=Path,
        help=(
            "optional reviewed candidate source declaration; defaults to "
            "the byte-identical committed HEAD manifest"
        ),
    )
    args = parser.parse_args()
    manifest = build_candidate_manifest(
        args.candidate_manifest,
        source_manifest=args.source_manifest,
    )
    print(
        json.dumps(
            summarize(manifest),
            indent=2,
            sort_keys=True,
        )
    )
    print(
        f"wrote nonpublishing full-build candidate manifest to "
        f"{args.candidate_manifest}"
    )


if __name__ == "__main__":
    main()
