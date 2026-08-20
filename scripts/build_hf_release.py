#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common import schema_record, sha256, write_json


def copy(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(target.suffix + ".tmp")
    shutil.copyfile(source, temporary)
    temporary.replace(target)


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    subprocess.run(
        [sys.executable, str(root / "scripts/verify_outputs.py")],
        check=True,
    )
    manifest = json.loads(
        (root / "release_manifest.json").read_text(encoding="utf-8")
    )
    releases = {
        "mpra": ("siraj-mpra", "HF_MPRA_DATASET_CARD.md"),
        "variant_pairs": (
            "siraj-variant-pairs",
            "HF_VARIANT_PAIRS_DATASET_CARD.md",
        ),
        "saturation": (
            "siraj-saturation-mutagenesis",
            "HF_SATURATION_DATASET_CARD.md",
        ),
    }
    for dataset_name, (directory, card) in releases.items():
        target_root = args.output / directory
        dataset = manifest["datasets"][dataset_name]
        public_files = {}
        for name, record in dataset["partitions"].items():
            if name == "schema":
                continue
            source = root / record["path"]
            target = target_root / source.name
            copy(source, target)
            public_files[name] = {
                **record,
                "path": target.name,
                "schema": schema_record(target),
                "sha256": sha256(target),
            }
        copy(root / card, target_root / "README.md")
        write_json(
            target_root / "release_manifest.json",
            {
                "paper": manifest["paper"],
                "zenodo_record": manifest["zenodo_record"],
                "source_files": manifest["source_files"],
                "oligo_design": manifest["oligo_design"],
                "published_view": {
                    "kind": "curated_model_ready",
                    "rows": dataset["rows"],
                    "schema": dataset["partitions"]["schema"],
                    "files": public_files,
                },
            },
        )
    print(f"built three curated Hugging Face releases under {args.output}")


if __name__ == "__main__":
    main()
