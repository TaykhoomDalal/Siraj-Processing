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
from release import safe_relative_path
from siraj_processing import MANIFEST_NAME


REPOSITORY_URL = "https://github.com/TaykhoomDalal/Siraj-Processing"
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


def git(root: Path, *arguments: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(root), *arguments],
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    )
    return result.stdout.strip()


def require_clean_head(root: Path) -> str:
    require(
        Path(git(root, "rev-parse", "--show-toplevel")).resolve() == root,
        "processing repository root differs from the Git worktree root",
    )
    status = git(
        root,
        "status",
        "--porcelain=v1",
        "--untracked-files=all",
    )
    require(
        not status,
        "Hugging Face releases require a clean HEAD so the processing link "
        "identifies the exact released code",
    )
    commit = git(root, "rev-parse", "HEAD")
    require(
        len(commit) == 40
        and all(character in "0123456789abcdef" for character in commit),
        f"invalid processing commit: {commit}",
    )
    return commit


def copy(source: Path, target: Path) -> None:
    require(
        source.is_file() and not source.is_symlink(),
        f"release source is not a plain file: {source}",
    )
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(target.suffix + ".tmp")
    temporary.unlink(missing_ok=True)
    shutil.copyfile(source, temporary)
    require(
        sha256(temporary) == sha256(source),
        f"staged copy differs: {source}",
    )
    os.replace(temporary, target)


def render_card(
    source: Path,
    target: Path,
    dataset_directory: str,
    processing_commit: str,
) -> None:
    require(
        source.is_file() and not source.is_symlink(),
        f"dataset card is not a plain file: {source}",
    )
    mutable_link = (
        f"{REPOSITORY_URL}/tree/main/{dataset_directory}"
    )
    immutable_link = (
        f"{REPOSITORY_URL}/tree/{processing_commit}/{dataset_directory}"
    )
    text = source.read_text(encoding="utf-8")
    require(
        text.count(mutable_link) == 1,
        f"dataset card must contain one processing-link template: {source}",
    )
    rendered = text.replace(mutable_link, immutable_link)
    normalized = " ".join(rendered.split())
    require(
        "pretty_name:" in rendered
        and "tags:" in rendered
        and "  - genomics" in rendered
        and "no canonical machine-learning split" in normalized
        and "no official evaluation metric" in normalized,
        f"dataset card metadata or evaluation caveat is incomplete: {source}",
    )
    require(
        immutable_link in rendered and "/tree/main/" not in rendered,
        f"dataset card lacks an immutable processing link: {source}",
    )
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(target.suffix + ".tmp")
    temporary.unlink(missing_ok=True)
    temporary.write_text(rendered, encoding="utf-8")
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


def publish_all(staged_releases: list[tuple[Path, Path]]) -> None:
    token = uuid.uuid4().hex
    output_root = staged_releases[0][1].parent
    backup_root = output_root / f".siraj-hf-backup-{token}"
    require(not backup_root.exists(), f"backup path exists: {backup_root}")
    backup_root.mkdir()
    backed_up = []
    published = []
    try:
        for _, target in staged_releases:
            if target.exists():
                require(
                    target.is_dir() and not target.is_symlink(),
                    f"release target is not a plain directory: {target}",
                )
                backup = backup_root / target.name
                os.replace(target, backup)
                backed_up.append((backup, target))
        for staged, target in staged_releases:
            os.replace(staged, target)
            published.append(target)
    except Exception:
        for target in reversed(published):
            if target.exists():
                shutil.rmtree(target)
        for backup, target in reversed(backed_up):
            if backup.exists():
                os.replace(backup, target)
        raise
    finally:
        if backup_root.exists():
            shutil.rmtree(backup_root)


def build_releases(
    root: Path,
    output_root: Path,
    processing_commit: str,
) -> None:
    manifest = json.loads(
        (root / MANIFEST_NAME).read_text(encoding="utf-8")
    )
    outputs = manifest["outputs"]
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
            dataset_directory = Path(card).parent
            expected = {"README.md"}
            for record in dataset["partitions"].values():
                relative = safe_relative_path(record["path"])
                require(
                    relative.parent == dataset_directory
                    and relative.suffix == ".parquet"
                    and not relative.name.endswith("-full.parquet"),
                    f"unsafe curated release path: {relative}",
                )
                require(
                    relative.name not in expected,
                    f"duplicate curated release filename: {relative.name}",
                )
                source = root / relative
                target = target_root / source.name
                copy(source, target)
                expected.add(target.name)
            render_card(
                root / card,
                target_root / "README.md",
                dataset_directory.as_posix(),
                processing_commit,
            )
            exact_flat_files(target_root, expected)
            staged_releases.append((target_root, output_root / directory))
        expected_files = {
            target: {child.name for child in staged.iterdir()}
            for staged, target in staged_releases
        }
        publish_all(staged_releases)
        for _, target in staged_releases:
            expected = expected_files[target]
            exact_flat_files(target, expected)
    finally:
        if staging_root.exists():
            shutil.rmtree(staging_root)


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    processing_commit = require_clean_head(root)
    requested_output = args.output.expanduser().absolute()
    require(
        not requested_output.is_symlink(),
        f"release output must not be a symlink: {requested_output}",
    )
    output_root = requested_output.resolve()
    require(
        output_root != root,
        "release output must not be the processing repository root",
    )
    output_root.mkdir(parents=True, exist_ok=True)
    require(
        output_root.is_dir() and not output_root.is_symlink(),
        f"release output is not a plain directory: {output_root}",
    )
    subprocess.run(
        [sys.executable, str(root / "scripts/verify_outputs.py")],
        check=True,
        timeout=900,
    )
    require(
        require_clean_head(root) == processing_commit,
        "processing HEAD changed during release verification",
    )
    build_releases(root, output_root, processing_commit)
    print(
        f"built three exact cards-plus-curated-Parquet releases under "
        f"{output_root}"
    )


if __name__ == "__main__":
    main()
