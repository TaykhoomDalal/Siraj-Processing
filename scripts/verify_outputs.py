#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow.compute as pc
import pyarrow.parquet as pq

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import require, schema_record, sha256
from release import manifest_view
from siraj_processing import (
    MANIFEST_NAME,
    ROOT,
    build_all,
    processing_identity,
    validate_runtime_lock,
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
        set(outputs["datasets"])
        == set(contracts)
        == {"mpra", "variant_pairs", "saturation"},
        "contract dataset set differs",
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
        require(
            len(schema_names) == len(dataset["arrow_schemas"]["curated"]),
            f"duplicate curated schema field: {name}",
        )
        require("split" not in schema_names, f"invented ML split column: {name}")
        sequence_records = contract["sequence_columns"]
        require(
            isinstance(sequence_records, list) and sequence_records,
            f"assay sequence declarations are missing: {name}",
        )
        sequence_columns = {record.get("name") for record in sequence_records}
        require(
            None not in sequence_columns
            and len(sequence_columns) == len(sequence_records)
            and all(
                isinstance(record.get("source"), str)
                and record["source"].strip()
                for record in sequence_records
            ),
            f"assay sequence declarations are incomplete: {name}",
        )
        targets = contract["target_columns"]
        require(
            set(targets) == {"primary", "auxiliary"}
            and isinstance(targets["primary"], list)
            and targets["primary"]
            and isinstance(targets["auxiliary"], list),
            f"assay target declarations are malformed: {name}",
        )
        target_columns = set(targets["primary"] + targets["auxiliary"])
        require(
            len(target_columns)
            == len(targets["primary"]) + len(targets["auxiliary"]),
            f"duplicate assay target declaration: {name}",
        )
        grouping_records = contract["grouping_ids"]
        require(
            isinstance(grouping_records, list) and grouping_records,
            f"assay grouping declarations are missing: {name}",
        )
        grouping_columns = {
            record.get("column") for record in grouping_records
        }
        require(
            None not in grouping_columns
            and len(grouping_columns) == len(grouping_records)
            and all(
                isinstance(record.get("unit"), str)
                and record["unit"].strip()
                for record in grouping_records
            ),
            f"assay grouping declarations are incomplete: {name}",
        )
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
            and isinstance(evaluation.get("known"), list)
            and evaluation["known"],
            f"assay evaluation status is incomplete: {name}",
        )
        require(
            isinstance(contract["coordinate_limitations"], list)
            and contract["coordinate_limitations"]
            and all(
                isinstance(limit, str) and limit.strip()
                for limit in contract["coordinate_limitations"]
            ),
            f"assay coordinate limitations are missing: {name}",
        )
        verify_concrete_dataset(name, dataset, contract)


def batch_array(batch, name: str, dtype=None) -> np.ndarray:
    values = batch.column(name).to_numpy(zero_copy_only=False)
    return np.asarray(values, dtype=dtype)


def verify_concrete_dataset(
    name: str,
    dataset: dict[str, Any],
    contract: dict[str, Any],
) -> None:
    sequence_columns = [
        record["name"] for record in contract["sequence_columns"]
    ]
    grouping_columns = [
        record["column"] for record in contract["grouping_ids"]
    ]
    access_column = contract["access_partition"]["column"]
    columns = set(sequence_columns + grouping_columns + [access_column])
    if name == "mpra":
        columns.update(
            {
                "alt_activity",
                "log2_skew",
                "log2_skew_log_padj",
                "ref_activity",
            }
        )
    elif name == "variant_pairs":
        columns.update(
            {
                "altalt_is_active",
                "altalt_log2_skew",
                "altref_is_active",
                "altref_log2_skew",
                "any_active",
                "interaction_log2_skew",
                "refalt_is_active",
                "refalt_log2_skew",
                "refref_is_active",
                "sequence_geometry_valid",
                "sequence_orientation",
            }
        )
    else:
        columns.update(
            {
                "activity",
                "baseline_activity",
                "is_indel",
                "log2_skew",
                "sequence_geometry_valid",
            }
        )
    schema_names = {
        field["name"] for field in dataset["arrow_schemas"]["curated"]
    }
    require(
        columns <= schema_names,
        f"concrete verification columns are missing: {name}",
    )

    rows = 0
    absolute_error_sum = 0.0
    finite_rows = 0
    nonidentical_rows = 0
    maximum_error = 0.0
    positive_infinities = 0
    rr_only_active_rows = 0
    indel_rows = 0
    sequence_pattern = "^[ACGTN]+$" if name == "mpra" else "^[ACGT]+$"
    for partition, record in dataset["partitions"].items():
        path = safe_output_path(record["path"])
        partition_rows = 0
        observed_cell_lines = set()
        parquet = pq.ParquetFile(path)
        for batch in parquet.iter_batches(
            columns=sorted(columns),
            batch_size=131_072,
        ):
            rows += batch.num_rows
            partition_rows += batch.num_rows
            for column in sequence_columns:
                values = batch.column(column)
                require(
                    values.null_count == 0
                    and pc.all(
                        pc.fill_null(
                            pc.match_substring_regex(
                                values,
                                sequence_pattern,
                            ),
                            False,
                        )
                    ).as_py(),
                    f"invalid assayed sequence values: {name}/{partition}",
                )
            for column in grouping_columns:
                require(
                    batch.column(column).null_count == 0,
                    f"null grouping identifier: {name}/{partition}/{column}",
                )
            cell_values = batch.column(access_column)
            require(
                cell_values.null_count == 0,
                f"null access partition: {name}/{partition}",
            )
            observed_cell_lines.update(pc.unique(cell_values).to_pylist())

            if name == "mpra":
                difference = (
                    batch_array(batch, "alt_activity", float)
                    - batch_array(batch, "ref_activity", float)
                    - batch_array(batch, "log2_skew", float)
                )
                finite = np.isfinite(difference)
                errors = np.abs(difference[finite])
                finite_rows += int(finite.sum())
                nonidentical_rows += int((errors > 1e-10).sum())
                absolute_error_sum += float(errors.sum())
                maximum_error = max(
                    maximum_error,
                    float(errors.max(initial=0.0)),
                )
                positive_infinities += int(
                    np.isposinf(
                        batch_array(batch, "log2_skew_log_padj", float)
                    ).sum()
                )
                require(
                    pc.all(
                        pc.invert(
                            pc.equal(
                                batch.column("sequence"),
                                batch.column("alt_sequence"),
                            )
                        )
                    ).as_py(),
                    f"MPRA allele sequences unexpectedly match: {partition}",
                )
            elif name == "variant_pairs":
                error = np.abs(
                    batch_array(batch, "interaction_log2_skew", float)
                    - batch_array(batch, "altalt_log2_skew", float)
                    + batch_array(batch, "altref_log2_skew", float)
                    + batch_array(batch, "refalt_log2_skew", float)
                )
                require(
                    np.isfinite(error).all(),
                    f"non-finite pair contrast: {partition}",
                )
                maximum_error = max(
                    maximum_error,
                    float(error.max(initial=0.0)),
                )
                nonreference_active = (
                    batch_array(batch, "altref_is_active", bool)
                    | batch_array(batch, "refalt_is_active", bool)
                    | batch_array(batch, "altalt_is_active", bool)
                )
                require(
                    np.array_equal(
                        batch_array(batch, "any_active", bool),
                        nonreference_active,
                    ),
                    f"variant-pair any_active semantics differ: {partition}",
                )
                rr_only_active_rows += int(
                    (
                        batch_array(batch, "refref_is_active", bool)
                        & ~nonreference_active
                    ).sum()
                )
                require(
                    batch.column("sequence_geometry_valid").null_count == 0
                    and pc.all(
                        batch.column("sequence_geometry_valid")
                    ).as_py(),
                    f"invalid variant-pair sequence geometry: {partition}",
                )
                require(
                    set(
                        pc.unique(
                            batch.column("sequence_orientation")
                        ).to_pylist()
                    )
                    == {"direct"},
                    f"unexpected variant-pair sequence orientation: {partition}",
                )
            else:
                error = np.abs(
                    batch_array(batch, "log2_skew", float)
                    - batch_array(batch, "activity", float)
                    + batch_array(batch, "baseline_activity", float)
                )
                require(
                    np.isfinite(error).all(),
                    f"non-finite saturation contrast: {partition}",
                )
                maximum_error = max(
                    maximum_error,
                    float(error.max(initial=0.0)),
                )
                require(
                    batch.column("sequence_geometry_valid").null_count == 0
                    and pc.all(
                        batch.column("sequence_geometry_valid")
                    ).as_py(),
                    f"invalid saturation sequence geometry: {partition}",
                )
                indel_rows += int(
                    batch_array(batch, "is_indel", bool).sum()
                )
        require(
            partition_rows == record["rows"],
            f"partition row declaration differs: {name}/{partition}",
        )
        require(
            observed_cell_lines == {partition.upper()},
            f"physical access partition values differ: {name}/{partition}",
        )

    require(rows == dataset["rows"], f"dataset row declaration differs: {name}")
    identity = dataset["measurement_identity"]
    if name == "mpra":
        require(
            identity.get("log2Skew_definition")
            == "published paired-model coefficient; not B_log2FC - A_log2FC",
            "MPRA paired-fit declaration differs",
        )
        require(
            finite_rows == identity.get("finite_rows")
            and nonidentical_rows
            == identity.get("rows_different_from_direct_subtraction")
            and positive_infinities
            == identity.get("log2_skew_log_padj_positive_infinity_rows"),
            "MPRA concrete measurement counts differ from manifest",
        )
        require(
            np.isclose(
                absolute_error_sum / finite_rows,
                identity.get("mean_absolute_direct_subtraction_difference"),
                rtol=1e-12,
                atol=1e-15,
            )
            and np.isclose(
                maximum_error,
                identity.get("maximum_absolute_direct_subtraction_difference"),
                rtol=1e-12,
                atol=1e-15,
            ),
            "MPRA paired-fit summary differs from manifest",
        )
    elif name == "variant_pairs":
        require(
            identity.get("formula")
            == (
                "int_log2Skew = altalt_log2Skew - altref_log2Skew "
                "- refalt_log2Skew"
            )
            and "RR baseline excluded"
            in identity.get("any_active_definition", "")
            and maximum_error <= 1e-10
            and np.isclose(
                maximum_error,
                identity.get("maximum_absolute_error"),
                rtol=1e-12,
                atol=1e-15,
            )
            and rr_only_active_rows == identity.get("rr_only_active_rows"),
            "variant-pair measurement declarations differ from data",
        )
    else:
        require(
            identity.get("formula")
            == "log2Skew = log2FC - log2FC_baseline"
            and maximum_error <= 1e-10
            and np.isclose(
                maximum_error,
                identity.get("maximum_absolute_error"),
                rtol=1e-12,
                atol=1e-15,
            )
            and indel_rows
            == dataset["sequence_geometry"].get("indel_rows"),
            "saturation measurement declarations differ from data",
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
    verify_assay_contracts(manifest)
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
        expected = manifest_view(observed, include_full=include_full)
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
    validate_runtime_lock()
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
