#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import require, sha256
from siraj_processing import MANIFEST_NAME


RELEASES = {
    "mpra": ("siraj-mpra", "MPRA/HF_DATASET_CARD.md"),
    "variant_pairs": (
        "siraj-variant-pairs",
        "Variant-Pairs/HF_DATASET_CARD.md",
    ),
    "saturation": (
        "siraj-saturation-mutagenesis",
        "Saturation-Mutagenesis/HF_DATASET_CARD.md",
    ),
}


def copy(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(target.suffix + ".tmp")
    temporary.unlink(missing_ok=True)
    shutil.copyfile(source, temporary)
    require(
        sha256(temporary) == sha256(source),
        f"staged copy differs: {source}",
    )
    os.replace(temporary, target)


def exact_flat_files(root: Path, expected: set[str]) -> None:
    observed = set()
    for child in root.iterdir():
        require(
            child.is_file() and not child.is_symlink(),
            f"unexpected staged release entry: {child}",
        )
        observed.add(child.name)
    require(
        observed == expected,
        f"release allowlist mismatch for {root}: "
        f"expected {sorted(expected)}, observed {sorted(observed)}",
    )


def publish(staged: Path, target: Path) -> None:
    token = uuid.uuid4().hex
    backup = target.with_name(f".{target.name}.backup-{token}")
    require(not backup.exists(), f"backup path already exists: {backup}")
    moved_existing = False
    if target.exists():
        require(
            target.is_dir() and not target.is_symlink(),
            f"release target is not a plain directory: {target}",
        )
        os.replace(target, backup)
        moved_existing = True
    try:
        os.replace(staged, target)
    except Exception:
        if moved_existing and backup.exists() and not target.exists():
            os.replace(backup, target)
        raise
    if moved_existing:
        shutil.rmtree(backup)


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    subprocess.run(
        [sys.executable, str(root / "scripts/verify_outputs.py")],
        check=True,
        timeout=900,
    )
    manifest = json.loads(
        (root / MANIFEST_NAME).read_text(encoding="utf-8")
    )
    outputs = manifest["outputs"]
    output_root = args.output.resolve()
    output_root.mkdir(parents=True, exist_ok=True)
    staging_root = output_root / (
        f".siraj-hf-staging-{uuid.uuid4().hex}"
    )
    require(not staging_root.exists(), f"staging path exists: {staging_root}")
    staging_root.mkdir()
    staged_releases = []
    try:
        for dataset_name, (directory, card) in RELEASES.items():
            target_root = staging_root / directory
            target_root.mkdir()
            dataset = outputs["datasets"][dataset_name]
            expected = {"README.md"}
            for record in dataset["partitions"].values():
                source = root / record["path"]
                target = target_root / source.name
                copy(source, target)
                expected.add(target.name)
            copy(root / card, target_root / "README.md")
            exact_flat_files(target_root, expected)
            staged_releases.append((target_root, output_root / directory))
        for staged, target in staged_releases:
            expected = {child.name for child in staged.iterdir()}
            publish(staged, target)
            exact_flat_files(target, expected)
    finally:
        if staging_root.exists():
            shutil.rmtree(staging_root)
    print(
        f"built three exact cards-plus-curated-Parquet releases under "
        f"{output_root}"
    )


if __name__ == "__main__":
    main()
