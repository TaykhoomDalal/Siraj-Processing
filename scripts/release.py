from __future__ import annotations

import fcntl
import json
import os
import shutil
import stat
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable

import pyarrow.parquet as pq

from common import (
    require,
    require_candidate_mode,
    schema_record,
    sha256,
    write_json,
)
from siraj_processing import (
    ROOT,
    build_all,
    candidate_manifest_path,
    load_manifest,
    validate_runtime_lock,
    validate_sources,
)


TRANSACTION_ROOT = ROOT / ".siraj-release-transaction"
TRANSACTION_JOURNAL = TRANSACTION_ROOT / "journal.json"
RELEASE_LOCK = ROOT / ".siraj-release.lock"


@contextmanager
def repository_release_lock(*, recover: bool = False):
    flags = (
        os.O_RDWR
        | os.O_CREAT
        | getattr(os, "O_CLOEXEC", 0)
        | getattr(os, "O_NOFOLLOW", 0)
    )
    descriptor = os.open(RELEASE_LOCK, flags, 0o600)
    try:
        metadata = os.fstat(descriptor)
        require(
            stat.S_ISREG(metadata.st_mode),
            f"release lock is not a regular file: {RELEASE_LOCK}",
        )
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        if recover:
            _recover_release_transaction()
        yield
    finally:
        fcntl.flock(descriptor, fcntl.LOCK_UN)
        os.close(descriptor)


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


def dataset_view(
    dataset: dict[str, Any],
    include_full: bool,
) -> dict[str, Any]:
    if include_full:
        return dataset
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
    return record


def output_entries(
    manifest: dict[str, Any],
    include_full: bool,
) -> list[tuple[Path, dict[str, Any], list[dict[str, str]]]]:
    entries = []
    for dataset in manifest["outputs"]["datasets"].values():
        for record in dataset["partitions"].values():
            entries.append(
                (
                    safe_relative_path(record["path"]),
                    record,
                    dataset["arrow_schemas"]["curated"],
                )
            )
        if include_full:
            for record in dataset.get("full_partitions", {}).values():
                entries.append(
                    (
                        safe_relative_path(record["path"]),
                        record,
                        dataset["arrow_schemas"]["full"],
                    )
                )
    return entries


def safe_relative_path(relative_text: str) -> Path:
    relative = Path(relative_text)
    require(
        not relative.is_absolute() and ".." not in relative.parts,
        f"unsafe release path: {relative}",
    )
    return relative


def verify_parquet(
    path: Path,
    record: dict[str, Any],
    schema: list[dict[str, str]],
    description: str,
) -> None:
    require(
        path.is_file() and not path.is_symlink(),
        f"missing or unsafe {description}: {path}",
    )
    require(
        path.stat().st_size == record["bytes"],
        f"{description} byte size differs from manifest: {path}",
    )
    metadata = pq.ParquetFile(path).metadata
    require(
        metadata.num_rows == record["rows"],
        f"{description} row count differs from manifest: {path}",
    )
    require(
        schema_record(path) == schema,
        f"{description} Arrow schema differs from manifest: {path}",
    )
    require(
        sha256(path) == record["sha256"],
        f"{description} SHA-256 differs from manifest: {path}",
    )


def verify_staged_outputs(
    staging_root: Path,
    manifest: dict[str, Any],
    include_full: bool,
) -> list[Path]:
    entries = output_entries(manifest, include_full=include_full)
    relative_paths = [relative for relative, _, _ in entries]
    require(
        len(relative_paths) == len(set(relative_paths)),
        "duplicate generated output path",
    )
    for relative, record, schema in entries:
        path = staging_root / relative
        verify_parquet(
            path,
            record,
            schema,
            "staged output",
        )
        with path.open("rb") as handle:
            os.fsync(handle.fileno())
    observed = {
        child.relative_to(staging_root)
        for child in staging_root.rglob("*")
        if child.is_file() or child.is_symlink()
    }
    require(
        observed == set(relative_paths),
        "staging allowlist mismatch: "
        f"expected={sorted(map(str, relative_paths))}, "
        f"observed={sorted(map(str, observed))}",
    )
    return relative_paths


def verify_staged_dataset(
    staging_root: Path,
    dataset: dict[str, Any],
    include_full: bool,
) -> None:
    records = [
        (
            safe_relative_path(record["path"]),
            record,
            dataset["arrow_schemas"]["curated"],
        )
        for record in dataset["partitions"].values()
    ]
    if include_full:
        records.extend(
            (
                safe_relative_path(record["path"]),
                record,
                dataset["arrow_schemas"]["full"],
            )
            for record in dataset.get("full_partitions", {}).values()
        )
    expected = {relative for relative, _, _ in records}
    require(len(expected) == len(records), "duplicate assay staging path")
    for relative, record, schema in records:
        verify_parquet(
            staging_root / relative,
            record,
            schema,
            "staged assay output",
        )
    observed = {
        child.relative_to(staging_root)
        for child in staging_root.rglob("*")
        if child.is_file() or child.is_symlink()
    }
    require(
        observed == expected,
        "assay staging allowlist mismatch: "
        f"expected={sorted(map(str, expected))}, "
        f"observed={sorted(map(str, observed))}",
    )


def sync_directory(path: Path) -> None:
    descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def write_journal(payload: dict[str, Any]) -> None:
    temporary = TRANSACTION_JOURNAL.with_suffix(".json.tmp")
    temporary.write_text(
        json.dumps(payload, allow_nan=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    with temporary.open("rb") as handle:
        os.fsync(handle.fileno())
    os.replace(temporary, TRANSACTION_JOURNAL)
    sync_directory(TRANSACTION_ROOT)


def _recover_release_transaction() -> None:
    if not TRANSACTION_ROOT.exists():
        return
    require(
        TRANSACTION_ROOT.is_dir() and not TRANSACTION_ROOT.is_symlink(),
        f"unsafe release transaction path: {TRANSACTION_ROOT}",
    )
    if not TRANSACTION_JOURNAL.is_file():
        entries = list(TRANSACTION_ROOT.iterdir())
        require(
            not entries
            or (
                len(entries) == 1
                and entries[0].name == "journal.json.tmp"
                and entries[0].is_file()
            ),
            "release transaction lacks a recovery journal",
        )
        shutil.rmtree(TRANSACTION_ROOT)
        sync_directory(ROOT)
        return
    journal = json.loads(TRANSACTION_JOURNAL.read_text(encoding="utf-8"))
    require(
        journal.get("version") == 1
        and journal.get("phase") in {"preparing", "publishing", "committed"}
        and isinstance(journal.get("targets"), list),
        "invalid release transaction journal",
    )
    if journal["phase"] == "publishing":
        for record in reversed(journal["targets"]):
            relative = safe_relative_path(record["path"])
            target = ROOT / relative
            backup = TRANSACTION_ROOT / "backup" / relative
            require(
                isinstance(record.get("existed"), bool),
                "invalid transaction target state",
            )
            if record["existed"]:
                if backup.exists():
                    require(
                        backup.is_file() and not backup.is_symlink(),
                        f"unsafe release backup: {backup}",
                    )
                    target.parent.mkdir(parents=True, exist_ok=True)
                    os.replace(backup, target)
                else:
                    require(
                        target.is_file() and not target.is_symlink(),
                        f"lost release target and backup: {target}",
                    )
            else:
                require(
                    not target.exists() or target.is_file(),
                    f"unexpected rollback target type: {target}",
                )
                target.unlink(missing_ok=True)
        for parent in {
            (ROOT / safe_relative_path(record["path"])).parent
            for record in journal["targets"]
        }:
            sync_directory(parent)
    shutil.rmtree(TRANSACTION_ROOT)
    sync_directory(ROOT)


def recover_release_transaction() -> None:
    with repository_release_lock():
        _recover_release_transaction()


def release_transaction(
    staging_root: Path | None,
    publish_paths: list[Path],
    remove_paths: list[Path],
    validate: Callable[[], None],
) -> None:
    with repository_release_lock(recover=True):
        all_paths = [*publish_paths, *remove_paths]
        require(
            len(all_paths) == len(set(all_paths)),
            "release transaction contains duplicate paths",
        )
        targets = []
        for relative in all_paths:
            relative = safe_relative_path(relative.as_posix())
            target = ROOT / relative
            require(not target.is_symlink(), f"unsafe release target: {target}")
            require(
                not target.exists() or target.is_file(),
                f"release target is not a file: {target}",
            )
            targets.append(
                {
                    "path": relative.as_posix(),
                    "existed": target.exists(),
                }
            )
        TRANSACTION_ROOT.mkdir()
        try:
            journal = {
                "version": 1,
                "phase": "preparing",
                "targets": targets,
            }
            write_journal(journal)
            backup_root = TRANSACTION_ROOT / "backup"
            for record in targets:
                if not record["existed"]:
                    continue
                relative = safe_relative_path(record["path"])
                target = ROOT / relative
                backup = backup_root / relative
                backup.parent.mkdir(parents=True, exist_ok=True)
                os.link(target, backup)
            if backup_root.exists():
                for directory in sorted(
                    {
                        backup_root,
                        *(path.parent for path in backup_root.rglob("*")),
                    },
                    key=lambda path: len(path.parts),
                    reverse=True,
                ):
                    sync_directory(directory)
            journal["phase"] = "publishing"
            write_journal(journal)
            for relative in publish_paths:
                require(staging_root is not None, "missing release staging root")
                source = staging_root / relative
                target = ROOT / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                os.replace(source, target)
            for relative in remove_paths:
                (ROOT / relative).unlink(missing_ok=True)
            for parent in {(ROOT / relative).parent for relative in all_paths}:
                sync_directory(parent)
            validate()
            journal["phase"] = "committed"
            write_journal(journal)
        except BaseException:
            _recover_release_transaction()
            raise
        shutil.rmtree(TRANSACTION_ROOT)
        sync_directory(ROOT)


def publish_staged_outputs(
    staging_root: Path,
    manifest: dict[str, Any],
    include_full: bool,
    remove_full: bool = False,
) -> None:
    relative_paths = verify_staged_outputs(
        staging_root,
        manifest,
        include_full=include_full,
    )
    remove_paths = []
    if remove_full:
        for dataset in manifest["outputs"]["datasets"].values():
            remove_paths.extend(
                safe_relative_path(record["path"])
                for record in dataset.get("full_partitions", {}).values()
            )

    def validate() -> None:
        for relative, record, schema in output_entries(
            manifest,
            include_full=include_full,
        ):
            verify_parquet(
                ROOT / relative,
                record,
                schema,
                "published output",
            )
        for relative in remove_paths:
            require(
                not (ROOT / relative).exists(),
                f"curated release retained full output: {relative}",
            )

    release_transaction(
        staging_root,
        relative_paths,
        remove_paths,
        validate,
    )


def remove_full_outputs(manifest: dict[str, Any]) -> int:
    paths = []
    for dataset in manifest["outputs"]["datasets"].values():
        for record in dataset.get("full_partitions", {}).values():
            relative = safe_relative_path(record["path"])
            require(
                relative.name.endswith("-full.parquet"),
                f"unexpected full-output filename: {relative}",
            )
            paths.append(relative)
    require(paths, "manifest declares no full outputs")

    def validate() -> None:
        for relative in paths:
            require(
                not (ROOT / relative).exists(),
                f"full output removal failed: {relative}",
            )

    release_transaction(None, [], paths, validate)
    return len(paths)


def stage_assay(
    *,
    dataset_name: str,
    output_root: Path,
    data_root: Path,
    full: bool,
    candidate_manifest: Path | None,
    candidate_manifest_sha256: str | None,
    processor: Callable[[Path, Path, bool], dict[str, Any]],
) -> dict[str, Any]:
    validate_runtime_lock()
    manifest = load_manifest(
        candidate_manifest,
        candidate_manifest_sha256,
    )
    requested = output_root.expanduser().absolute()
    require(
        requested.resolve(strict=False) != ROOT.resolve(),
        "per-assay staging output must not be the repository root",
    )
    require(
        not requested.exists() and not requested.is_symlink(),
        f"per-assay staging output already exists: {requested}",
    )
    before = validate_sources(data_root, manifest)
    requested.mkdir(parents=True)
    try:
        result = processor(requested, data_root, full)
        require(
            dataset_view(result, include_full=full)
            == dataset_view(
                manifest["outputs"]["datasets"][dataset_name],
                include_full=full,
            ),
            f"{dataset_name} staging differs from the selected manifest",
        )
        verify_staged_dataset(requested, result, include_full=full)
        require(
            before == validate_sources(data_root, manifest),
            f"source changed during {dataset_name} staging",
        )
    except BaseException:
        shutil.rmtree(requested, ignore_errors=True)
        raise
    return result


def build_candidate_manifest(
    candidate_path: Path,
    source_manifest: Path | None = None,
) -> dict[str, Any]:
    validate_runtime_lock()
    candidate_path = candidate_manifest_path(candidate_path)
    base = load_manifest(source_manifest)
    with tempfile.TemporaryDirectory(
        prefix=".siraj-processing-staging-",
        dir=ROOT,
    ) as temporary:
        staging_root = Path(temporary)
        candidate = build_all(
            staging_root,
            full=True,
            manifest=base,
        )
        verify_staged_outputs(staging_root, candidate, include_full=True)
    write_json(candidate_path, candidate)
    return candidate


def build_release(
    *,
    full: bool,
    candidate_manifest: Path | None = None,
    candidate_manifest_sha256: str | None = None,
    remove_full: bool = False,
) -> dict[str, Any]:
    require(
        not (full and remove_full),
        "a full release cannot remove full outputs",
    )
    require_candidate_mode(
        candidate_manifest,
        full=full,
        curated_only=remove_full,
    )
    recover_release_transaction()
    validate_runtime_lock()
    expected = load_manifest(
        candidate_manifest,
        candidate_manifest_sha256,
    )
    with tempfile.TemporaryDirectory(
        prefix=".siraj-processing-staging-",
        dir=ROOT,
    ) as temporary:
        staging_root = Path(temporary)
        candidate = build_all(
            staging_root,
            full=full,
            manifest=expected,
        )
        require(
            manifest_view(candidate, include_full=full)
            == manifest_view(expected, include_full=full),
            "processed release differs from the selected golden manifest; "
            "outputs were not replaced. Maintainers must generate and review "
            "an explicit candidate manifest before refresh publication",
        )
        publish_staged_outputs(
            staging_root,
            expected,
            include_full=full,
            remove_full=remove_full,
        )
    return candidate
