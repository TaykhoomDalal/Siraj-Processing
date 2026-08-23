#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import require, schema_record, sha256
from siraj_processing import (
    ASSAY_CONTRACTS,
    MANIFEST_NAME,
    ROOT,
    build_all,
    processing_identity,
    validate_sources,
)


STATIC_DATASET_FILES = {
    "MPRA": {"HF_DATASET_CARD.md", "README.md", "process.py"},
    "Variant-Pairs": {"HF_DATASET_CARD.md", "README.md", "process.py"},
    "Saturation-Mutagenesis": {
        "HF_DATASET_CARD.md",
        "README.md",
        "process.py",
    },
}


def without_full(manifest: dict[str, Any]) -> dict[str, Any]:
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


def manifest_records(
    manifest: dict[str, Any],
    include_full: bool,
) -> list[tuple[str, str, str, dict[str, Any]]]:
    records = []
    for dataset_name, dataset in manifest["outputs"]["datasets"].items():
        for partition_name, record in dataset["partitions"].items():
            records.append(
                (dataset_name, "curated", partition_name, record)
            )
        if include_full:
            for partition_name, record in dataset.get(
                "full_partitions", {}
            ).items():
                records.append(
                    (dataset_name, "full", partition_name, record)
                )
    return records


def safe_output_path(relative_text: str) -> Path:
    relative = Path(relative_text)
    require(not relative.is_absolute(), f"absolute output path: {relative}")
    require(".." not in relative.parts, f"unsafe output path: {relative}")
    path = (ROOT / relative).resolve()
    require(
        path.is_relative_to(ROOT.resolve()),
        f"output path escapes repository: {relative}",
    )
    return path


def verify_record(
    dataset: dict[str, Any],
    view: str,
    partition: str,
    record: dict[str, Any],
) -> None:
    path = safe_output_path(record["path"])
    require(path.is_file(), f"missing {view} output: {path}")
    require(
        path.stat().st_size == record["bytes"],
        f"byte-size mismatch: {path}",
    )
    metadata = pq.ParquetFile(path).metadata
    require(
        metadata.num_rows == record["rows"],
        f"row-count mismatch: {path}",
    )
    require(
        schema_record(path) == dataset["arrow_schemas"][view],
        f"Arrow schema mismatch: {path}",
    )
    require(
        sha256(path) == record["sha256"],
        f"SHA-256 mismatch: {path}",
    )
    require(partition, f"empty partition name: {path}")


def verify_closed_world(
    manifest: dict[str, Any],
    include_full: bool,
) -> None:
    declared_records = manifest_records(manifest, include_full=True)
    declared_paths = [record["path"] for *_, record in declared_records]
    require(
        len(declared_paths) == len(set(declared_paths)),
        "duplicate output path in manifest",
    )
    for relative in declared_paths:
        safe_output_path(relative)
    allowed = set(declared_paths)
    required = {
        record["path"]
        for *_, record in manifest_records(
            manifest,
            include_full=include_full,
        )
    }
    for directory, static_names in STATIC_DATASET_FILES.items():
        root = ROOT / directory
        require(root.is_dir(), f"missing dataset directory: {root}")
        static_paths = {f"{directory}/{name}" for name in static_names}
        allowed.update(static_paths)
        required.update(static_paths)
        for child in root.iterdir():
            if child.is_dir() and child.name == "__pycache__":
                continue
            require(
                child.is_file() or child.is_symlink(),
                f"unexpected output-side directory: {child}",
            )
            relative = child.relative_to(ROOT).as_posix()
            require(
                relative in allowed,
                f"unexpected stale output or sidecar: {relative}",
            )
    observed = {
        child.relative_to(ROOT).as_posix()
        for directory in STATIC_DATASET_FILES
        for child in (ROOT / directory).iterdir()
        if not (child.is_dir() and child.name == "__pycache__")
    }
    require(
        required <= observed,
        f"missing required output/static files: {sorted(required - observed)}",
    )


def verify_assay_contracts(manifest: dict[str, Any]) -> None:
    outputs = manifest["outputs"]
    contracts = manifest["contracts"]
    require(
        contracts == ASSAY_CONTRACTS
        and set(outputs["datasets"]) == set(contracts),
        "contract dataset set or definitions differ",
    )
    for name, contract in contracts.items():
        dataset = outputs["datasets"][name]
        require(
            set(contract)
            == {
                "sequence_columns",
                "target_columns",
                "access_partition",
                "grouping_ids",
                "evaluation_status",
                "coordinate_limitations",
            },
            f"assay-contract fields differ: {name}",
        )
        schema_names = {
            field["name"]
            for field in dataset["arrow_schemas"]["curated"]
        }
        sequence_columns = {
            record["name"] for record in contract["sequence_columns"]
        }
        target_columns = {
            column
            for kind in ("primary", "auxiliary")
            for column in contract["target_columns"][kind]
        }
        grouping_columns = {
            record["column"] for record in contract["grouping_ids"]
        }
        access = contract["access_partition"]
        require(
            sequence_columns
            | target_columns
            | grouping_columns
            | {access["column"]}
            <= schema_names,
            f"assay-contract columns missing from curated schema: {name}",
        )
        require(
            all(record.get("source") for record in contract["sequence_columns"])
            and all(record.get("unit") for record in contract["grouping_ids"]),
            f"assay-contract sequence/group semantics are incomplete: {name}",
        )
        require(
            access
            == {
                "column": "cell_line",
                "kind": "physical_access_partition",
                "is_machine_learning_split": False,
            },
            f"assay access-partition semantics differ: {name}",
        )
        require(
            sorted(dataset["partitions"])
            == sorted(outputs["hugging_face"]["splits"][name]),
            f"assay access partitions differ from output files: {name}",
        )
        evaluation = contract["evaluation_status"]
        require(
            evaluation.get("official_ml_split") is None
            and evaluation.get("official_evaluation_metric") is None
            and set(evaluation.get("unknown", []))
            == {"official_ml_split", "official_evaluation_metric"}
            and evaluation.get("known"),
            f"assay evaluation status is incomplete: {name}",
        )
        require(
            all(contract["coordinate_limitations"]),
            f"assay coordinate limitations are missing: {name}",
        )


def verify_manifest(
    manifest: dict[str, Any],
    include_full: bool,
) -> tuple[int, int]:
    require(
        manifest.get("manifest_version") == 3
        and set(manifest)
        == {"manifest_version", "sources", "outputs", "contracts"},
        "unsupported or malformed unified manifest",
    )
    outputs = manifest["outputs"]
    require(
        outputs.get("processing") == processing_identity(),
        "processing or environment identity differs from manifest",
    )
    validate_sources()
    verify_assay_contracts(manifest)
    verify_closed_world(manifest, include_full=include_full)
    records = manifest_records(manifest, include_full=include_full)
    require(records, "manifest has no requested outputs")
    for dataset_name, view, partition, record in records:
        dataset = outputs["datasets"][dataset_name]
        require(
            view in dataset["arrow_schemas"],
            f"missing {view} Arrow schema: {dataset_name}",
        )
        verify_record(dataset, view, partition, record)
    full_count = sum(view == "full" for _, view, _, _ in records)
    return len(records) - full_count, full_count


def reconstruct(
    observed: dict[str, Any],
    include_full: bool,
) -> None:
    with tempfile.TemporaryDirectory(
        prefix=".siraj-verification-staging-",
        dir=ROOT,
    ) as temporary:
        rebuilt_root = Path(temporary)
        rebuilt = build_all(rebuilt_root, full=include_full)
        expected = observed if include_full else without_full(observed)
        require(
            rebuilt == expected,
            "same-implementation reconstruction manifest differs",
        )
        for _, _, _, record in manifest_records(
            observed,
            include_full=include_full,
        ):
            original = safe_output_path(record["path"])
            regenerated = rebuilt_root / record["path"]
            require(
                sha256(original) == sha256(regenerated),
                f"same-implementation reconstruction differs: "
                f"{record['path']}",
            )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--curated-only",
        action="store_true",
        help="explicitly opt out of verifying manifest-declared full outputs",
    )
    parser.add_argument(
        "--reconstruct",
        action="store_true",
        help=(
            "also rebuild with this same implementation in repository-local "
            "staging and compare exact manifests and hashes"
        ),
    )
    parser.add_argument(
        "--full",
        action="store_true",
        help=argparse.SUPPRESS,
    )
    args = parser.parse_args()
    require(
        not (args.curated_only and args.full),
        "--curated-only and deprecated --full are mutually exclusive",
    )
    manifest_path = ROOT / MANIFEST_NAME
    require(manifest_path.is_file(), f"missing {MANIFEST_NAME}")
    observed = json.loads(manifest_path.read_text(encoding="utf-8"))
    include_full = not args.curated_only
    curated_count, full_count = verify_manifest(
        observed,
        include_full=include_full,
    )
    if args.reconstruct:
        reconstruct(observed, include_full=include_full)
    message = (
        f"verified {curated_count} curated output files"
        + (f" and {full_count} full output files" if include_full else "")
    )
    if args.reconstruct:
        message += " against the manifest and same-implementation reconstruction"
    else:
        message += (
            " against the committed manifest; no assay rows were rebuilt"
        )
    print(message)


if __name__ == "__main__":
    main()
