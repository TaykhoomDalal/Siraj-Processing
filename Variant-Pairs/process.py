#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from siraj_processing import (
    DATA_ROOT,
    process_variant_pairs,
)
from common import require_candidate_mode
from release import stage_assay


def main() -> None:
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--full", action="store_true")
    mode.add_argument("--curated-only", action="store_true")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--candidate-manifest",
        type=Path,
        help="reviewed-refresh staging mode only",
    )
    parser.add_argument("--candidate-manifest-sha256")
    args = parser.parse_args()
    require_candidate_mode(
        args.candidate_manifest,
        full=args.full,
        curated_only=args.curated_only,
    )
    result = stage_assay(
        dataset_name="variant_pairs",
        output_root=args.output,
        data_root=DATA_ROOT,
        full=args.full,
        candidate_manifest=args.candidate_manifest,
        candidate_manifest_sha256=args.candidate_manifest_sha256,
        processor=process_variant_pairs,
    )
    print(json.dumps(result, indent=2, sort_keys=True))
    print(f"staged nonpublishing variant-pair outputs under {args.output}")


if __name__ == "__main__":
    main()
