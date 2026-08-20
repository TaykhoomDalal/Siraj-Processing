#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common import require, sha256
from siraj_processing import ROOT, build_all, validate_sources


def without_full(manifest: dict) -> dict:
    return {
        **manifest,
        "datasets": {
            name: {
                key: value
                for key, value in dataset.items()
                if key != "full_partitions"
            }
            for name, dataset in manifest["datasets"].items()
        },
    }


def parquet_paths(manifest: dict, include_full: bool) -> list[str]:
    sections = ["partitions"]
    if include_full:
        sections.append("full_partitions")
    return sorted(
        record["path"]
        for dataset in manifest["datasets"].values()
        for section in sections
        for name, record in dataset[section].items()
        if name != "schema"
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--full",
        action="store_true",
        help="also reconstruct and compare every *-full.parquet file",
    )
    args = parser.parse_args()
    manifest_path = ROOT / "release_manifest.json"
    require(manifest_path.is_file(), "missing release_manifest.json")
    observed = json.loads(manifest_path.read_text(encoding="utf-8"))
    full_flags = {
        "full_partitions" in dataset
        for dataset in observed["datasets"].values()
    }
    require(len(full_flags) == 1, "inconsistent full-output manifest")
    if args.full:
        require(full_flags == {True}, "manifest has no full outputs")
    inputs_before = validate_sources()
    with tempfile.TemporaryDirectory(
        prefix="siraj-processing-verify-"
    ) as temporary:
        rebuilt_root = Path(temporary)
        rebuilt = build_all(rebuilt_root, full=args.full)
        if args.full:
            require(rebuilt == observed, "rebuilt release manifest differs")
        else:
            require(
                without_full(rebuilt) == without_full(observed),
                "rebuilt curated release manifest differs",
            )
        for relative in parquet_paths(observed, args.full):
            original = ROOT / relative
            regenerated = rebuilt_root / relative
            require(original.is_file(), f"missing output: {original}")
            require(
                sha256(original) == sha256(regenerated),
                f"reconstructed parquet differs: {relative}",
            )
    require(inputs_before == validate_sources(), "source changed during verify")
    print(
        "reconstructed and verified curated outputs for 2,720,352 MPRA "
        "rows, 33,820 variant-pair rows, and 454,092 saturation rows"
        + (" plus every full-column output" if args.full else "")
    )


if __name__ == "__main__":
    main()
