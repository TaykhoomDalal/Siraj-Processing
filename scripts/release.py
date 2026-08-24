from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Any

from common import require, sha256, write_json
from siraj_processing import (
    MANIFEST_NAME,
    ROOT,
    build_all,
    load_manifest,
    validate_runtime_lock,
)


def manifest_view(
    manifest: dict[str, Any],
    include_full: bool,
) -> dict[str, Any]:
    if include_full:
        return manifest
    datasets = {}
    for name, dataset in manifest["outputs"]["datasets"].items():
        record = {
            key: value
            for key, value in dataset.items()
            if key != "full_partitions"
        }
        record["arrow_schemas"] = {
            key: value
            for key, value in dataset["arrow_schemas"].items()
            if key != "full"
        }
        datasets[name] = record
    return {
        **manifest,
        "outputs": {
            **manifest["outputs"],
            "datasets": datasets,
        },
    }


def output_records(
    manifest: dict[str, Any],
    include_full: bool,
) -> list[dict[str, Any]]:
    records = []
    for dataset in manifest["outputs"]["datasets"].values():
        records.extend(dataset["partitions"].values())
        if include_full:
            records.extend(dataset.get("full_partitions", {}).values())
    return records


def safe_relative_path(relative_text: str) -> Path:
    relative = Path(relative_text)
    require(
        not relative.is_absolute() and ".." not in relative.parts,
        f"unsafe release path: {relative}",
    )
    return relative


def verify_staged_outputs(
    staging_root: Path,
    manifest: dict[str, Any],
    include_full: bool,
    include_manifest: bool = False,
) -> list[Path]:
    records = output_records(manifest, include_full=include_full)
    relative_paths = [safe_relative_path(record["path"]) for record in records]
    require(
        len(relative_paths) == len(set(relative_paths)),
        "duplicate generated output path",
    )
    for relative, record in zip(relative_paths, records, strict=True):
        path = staging_root / relative
        require(
            path.is_file() and not path.is_symlink(),
            f"missing or unsafe staged output: {path}",
        )
        require(
            path.stat().st_size == record["bytes"]
            and sha256(path) == record["sha256"],
            f"staged output differs from candidate manifest: {path}",
        )
    expected = set(relative_paths)
    if include_manifest:
        expected.add(Path(MANIFEST_NAME))
    observed = {
        child.relative_to(staging_root)
        for child in staging_root.rglob("*")
        if child.is_file() or child.is_symlink()
    }
    require(
        observed == expected,
        "staging allowlist mismatch: "
        f"expected={sorted(map(str, expected))}, "
        f"observed={sorted(map(str, observed))}",
    )
    return relative_paths


def publish_staged_outputs(
    staging_root: Path,
    manifest: dict[str, Any],
    include_full: bool,
    include_manifest: bool = False,
) -> None:
    relative_paths = verify_staged_outputs(
        staging_root,
        manifest,
        include_full=include_full,
        include_manifest=include_manifest,
    )
    if include_manifest:
        relative_paths.append(Path(MANIFEST_NAME))
    with tempfile.TemporaryDirectory(
        prefix=".siraj-release-backup-",
        dir=ROOT,
    ) as temporary:
        backup_root = Path(temporary)
        backed_up = set()
        published = []
        try:
            for relative in relative_paths:
                source = staging_root / relative
                target = ROOT / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                require(
                    not target.is_symlink(),
                    f"refusing to replace symlink: {target}",
                )
                if target.exists():
                    require(
                        target.is_file(),
                        f"release target is not a file: {target}",
                    )
                    backup = backup_root / relative
                    backup.parent.mkdir(parents=True, exist_ok=True)
                    os.link(target, backup)
                    backed_up.add(relative)
                os.replace(source, target)
                published.append(relative)
            for relative, record in zip(
                relative_paths[: len(output_records(manifest, include_full))],
                output_records(manifest, include_full),
                strict=True,
            ):
                target = ROOT / relative
                require(
                    target.stat().st_size == record["bytes"]
                    and sha256(target) == record["sha256"],
                    f"published output failed verification: {target}",
                )
        except Exception:
            for relative in reversed(published):
                target = ROOT / relative
                backup = backup_root / relative
                if relative in backed_up:
                    os.replace(backup, target)
                else:
                    target.unlink(missing_ok=True)
            raise


def build_release(
    *,
    full: bool,
    refresh_manifest: bool = False,
) -> dict[str, Any]:
    require(
        full or not refresh_manifest,
        "the golden manifest must be refreshed from a full build",
    )
    validate_runtime_lock()
    committed = load_manifest()
    with tempfile.TemporaryDirectory(
        prefix=".siraj-processing-staging-",
        dir=ROOT,
    ) as temporary:
        staging_root = Path(temporary)
        candidate = build_all(staging_root, full=full)
        if not refresh_manifest:
            require(
                manifest_view(candidate, include_full=full)
                == manifest_view(committed, include_full=full),
                "processed release differs from the committed golden "
                "manifest; outputs were not replaced. Maintainers may run "
                "scripts/refresh_manifest.py after reviewing intentional "
                "changes",
            )
        if refresh_manifest:
            write_json(staging_root / MANIFEST_NAME, candidate)
        publish_staged_outputs(
            staging_root,
            candidate,
            include_full=full,
            include_manifest=refresh_manifest,
        )
    return candidate
