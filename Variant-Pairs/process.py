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
from release import stage_assay


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--full", action="store_true")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--candidate-manifest",
        type=Path,
        help="reviewed-refresh staging mode only",
    )
    args = parser.parse_args()
    result = stage_assay(
        dataset_name="variant_pairs",
        output_root=args.output,
        data_root=DATA_ROOT,
        full=args.full,
        candidate_manifest=args.candidate_manifest,
        processor=process_variant_pairs,
    )
    print(json.dumps(result, indent=2, sort_keys=True))
    print(f"staged nonpublishing variant-pair outputs under {args.output}")


if __name__ == "__main__":
    main()
