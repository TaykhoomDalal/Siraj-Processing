#!/usr/bin/env python3
from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import re
import sys
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any

import numpy as np
import openpyxl
import pyarrow.compute as pc
import pyarrow.parquet as pq

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import require, require_candidate_mode, schema_record, sha256
from release import manifest_view, repository_release_lock
from siraj_processing import (
    DATA_ROOT,
    ROOT,
    build_all,
    load_manifest,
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


def audit_variant_alleles(variant: str) -> tuple[str, str]:
    fields = str(variant).strip().replace("chr:", "chr").split(":")
    require(
        len(fields) == 4
        and fields[2]
        and fields[3]
        and set(fields[2] + fields[3]) <= set("ACGT"),
        f"invalid audited variant identifier: {variant}",
    )
    return fields[2], fields[3]


def audit_text_id(prefix: str, values: tuple[str, ...]) -> str:
    digest = hashlib.sha256("\0".join(values).encode("utf-8")).hexdigest()
    return prefix + digest[:24]


def verify_pair_grouping(
    released_rows: dict[int, tuple[str, ...]],
    designs: dict[str, tuple[Any, ...]],
    dataset: dict[str, Any],
) -> None:
    source_rows = []
    with gzip.open(
        DATA_ROOT / "source/haplos_master_table.txt.gz",
        "rt",
        encoding="utf-8",
        newline="",
    ) as handle:
        reader = csv.DictReader(handle, delimiter="\t")
        require(
            {
                "v1",
                "v2",
                "center_var",
                "window",
            }
            <= set(reader.fieldnames or []),
            "variant-pair source identity columns are missing",
        )
        source_rows = list(reader)
    require(
        len(source_rows) == dataset["rows"]
        and set(released_rows) == set(range(len(source_rows))),
        "variant-pair source row identities differ",
    )

    normalized_pairs = []
    unordered_pairs = []
    for source_index, source in enumerate(source_rows):
        released = released_rows[source_index]
        (
            pair_id,
            ordered_pair_id,
            variant_pair_group_id,
            component_id,
            variant1,
            variant2,
            center_variant,
            window,
        ) = released
        require(
            (
                variant1,
                variant2,
                center_variant,
                window,
            )
            == (
                source["v1"],
                source["v2"],
                source["center_var"],
                source["window"],
            ),
            f"variant-pair source row changed: {source_index}",
        )
        normalized_pair = (
            str(source["v1"]).strip().replace("chr:", "chr"),
            str(source["v2"]).strip().replace("chr:", "chr"),
        )
        unordered_pair = tuple(sorted(normalized_pair))
        normalized_pairs.append(normalized_pair)
        unordered_pairs.append(unordered_pair)
        design_key = (
            *normalized_pair,
            str(source["center_var"]).strip().lower(),
            str(source["window"]).strip().lower(),
        )
        require(
            pair_id == audit_text_id("design_", design_key)
            and ordered_pair_id
            == audit_text_id("ordered_pair_", normalized_pair)
            and variant_pair_group_id
            == audit_text_id("variant_pair_", unordered_pair),
            f"variant-pair canonical identity differs: {source_index}",
        )

    unique_unordered_pairs = sorted(set(unordered_pairs))
    parent = {
        variant: variant
        for pair in unique_unordered_pairs
        for variant in pair
    }

    def find(variant: str) -> str:
        while parent[variant] != variant:
            parent[variant] = parent[parent[variant]]
            variant = parent[variant]
        return variant

    for first, second in unique_unordered_pairs:
        first_root = find(first)
        second_root = find(second)
        if first_root != second_root:
            parent[max(first_root, second_root)] = min(first_root, second_root)

    component_members: dict[str, list[str]] = {}
    for variant in sorted(parent):
        component_members.setdefault(find(variant), []).append(variant)
    expected_component_ids = {
        root: audit_text_id("component_", tuple(members))
        for root, members in component_members.items()
    }
    component_pair_counts = Counter()
    for pair in unique_unordered_pairs:
        component_pair_counts[expected_component_ids[find(pair[0])]] += 1
    for source_index, pair in enumerate(normalized_pairs):
        expected_component_id = expected_component_ids[find(pair[0])]
        require(
            released_rows[source_index][3] == expected_component_id
            and expected_component_id == expected_component_ids[find(pair[1])],
            f"variant-pair component identity differs: {source_index}",
        )

    design_groups = {}
    for released in released_rows.values():
        pair_id, _, variant_pair_group_id, component_id, *_ = released
        record = (variant_pair_group_id, component_id)
        require(
            pair_id not in design_groups or design_groups[pair_id] == record,
            f"variant-pair design grouping differs across rows: {pair_id}",
        )
        design_groups[pair_id] = record
    cycle_designs: dict[tuple[str, ...], set[str]] = {}
    cycle_groups: dict[tuple[str, ...], set[str]] = {}
    for pair_id, record in designs.items():
        cycle = tuple(record[2:6])
        cycle_designs.setdefault(cycle, set()).add(pair_id)
        cycle_groups.setdefault(cycle, set()).add(design_groups[pair_id][0])
    require(
        all(len(groups) == 1 for groups in cycle_groups.values()),
        "identical four-state cycles cross variant-pair groups",
    )
    duplicated_cycle_sizes = [
        len(pair_ids)
        for pair_ids in cycle_designs.values()
        if len(pair_ids) > 1
    ]
    expected_summary = {
        "variants": len(parent),
        "ordered_variant_pairs": len(set(normalized_pairs)),
        "variant_pair_groups": len(unique_unordered_pairs),
        "components": len(component_members),
        "largest_component_variants": max(map(len, component_members.values())),
        "largest_component_pairs": max(component_pair_counts.values()),
        "identical_four_state_cycle_groups": len(duplicated_cycle_sizes),
        "designs_in_identical_four_state_cycle_groups": sum(
            duplicated_cycle_sizes
        ),
    }
    require(
        dataset.get("variant_grouping") == expected_summary,
        "independent variant-pair grouping summary differs from manifest",
    )


def audit_replacement(
    source: str,
    target: str,
    reference: str,
    alternate: str,
) -> bool:
    if len(target) != len(source) - len(reference) + len(alternate):
        return False
    start = 0
    while True:
        offset = source.find(reference, start)
        if offset < 0:
            return False
        if (
            source[:offset]
            + alternate
            + source[offset + len(reference) :]
            == target
        ):
            return True
        start = offset + 1


def audit_reverse_complement(sequence: str) -> str:
    return sequence.translate(str.maketrans("ACGT", "TGCA"))[::-1]


def audit_orientations(
    source: str,
    target: str,
    reference: str,
    alternate: str,
) -> set[str]:
    orientations = set()
    if audit_replacement(source, target, reference, alternate):
        orientations.add("direct")
    if audit_replacement(
        source,
        target,
        audit_reverse_complement(reference),
        audit_reverse_complement(alternate),
    ):
        orientations.add("reverse_complement")
    return orientations


def verify_mpra_geometry(
    designs: set[tuple[str, str, str, str, str]],
    dataset: dict[str, Any],
) -> None:
    variants: dict[str, tuple[str, str, str, str]] = {}
    padded = set()
    for variant, reference, alternate, sequence, alt_sequence in designs:
        parsed_reference, parsed_alternate = audit_variant_alleles(variant)
        require(
            (reference, alternate) == (parsed_reference, parsed_alternate),
            f"MPRA variant and ref/alt fields disagree: {variant}",
        )
        require(
            audit_replacement(
                sequence,
                alt_sequence,
                reference,
                alternate,
            ),
            f"MPRA alleles are not an exact declared replacement: {variant}",
        )
        record = (reference, alternate, sequence, alt_sequence)
        require(
            variant not in variants or variants[variant] == record,
            f"MPRA variant maps to inconsistent allele sequences: {variant}",
        )
        variants[variant] = record
        if "N" in sequence or "N" in alt_sequence:
            padded.add(variant)
    workbook = openpyxl.load_workbook(
        DATA_ROOT / "source/41586_2026_10121_MOESM4_ESM.xlsx",
        read_only=True,
        data_only=True,
    )
    sheet_name = "S2.Variant Oligo Seqs"
    require(sheet_name in workbook.sheetnames, "MPRA oligo worksheet is missing")
    sheet = workbook[sheet_name]
    header = [
        cell.value for cell in next(sheet.iter_rows(min_row=2, max_row=2))
    ]
    require(
        header == ["Variant", "Allele 1 Oligo", "Allele 2 Oligo"],
        "MPRA oligo worksheet header changed",
    )
    source_variants = set()
    source_padded = 0
    for values in sheet.iter_rows(min_row=3, values_only=True):
        if all(value is None for value in values):
            continue
        require(
            len(values) == 3 and all(value is not None for value in values),
            "incomplete MPRA oligo worksheet row",
        )
        variant = str(values[0]).strip()
        sequence = str(values[1]).strip().upper()
        alt_sequence = str(values[2]).strip().upper()
        reference, alternate = audit_variant_alleles(variant)
        require(
            variant not in source_variants
            and set(sequence + alt_sequence) <= set("ACGTN")
            and audit_replacement(
                sequence,
                alt_sequence,
                reference,
                alternate,
            ),
            f"invalid independent MPRA source geometry: {variant}",
        )
        source_variants.add(variant)
        source_padded += int("N" in sequence or "N" in alt_sequence)
        if variant in variants:
            require(
                variants[variant]
                == (reference, alternate, sequence, alt_sequence),
                f"released MPRA geometry differs from source: {variant}",
            )
    geometry = dataset["sequence_geometry"]
    require(
        len(variants) == dataset.get("unique_variants")
        and variants.keys() <= source_variants
        and len(source_variants)
        == geometry.get("valid_exact_allele_replacements")
        and source_padded
        == geometry.get("official_variants_with_n_padding")
        and len(padded) <= source_padded,
        "independently reconstructed MPRA geometry differs from manifest",
    )


def verify_pair_geometry(
    designs: dict[str, tuple[Any, ...]],
    dataset: dict[str, Any],
) -> None:
    released_records = set()
    for pair_id, record in designs.items():
        (
            variant1,
            variant2,
            sequence,
            altref_sequence,
            refalt_sequence,
            altalt_sequence,
            declared_orientation,
            declared_valid,
        ) = record
        variant1_reference, variant1_alternate = audit_variant_alleles(
            variant1
        )
        variant2_reference, variant2_alternate = audit_variant_alleles(
            variant2
        )
        transitions = (
            audit_orientations(
                sequence,
                altref_sequence,
                variant1_reference,
                variant1_alternate,
            ),
            audit_orientations(
                sequence,
                refalt_sequence,
                variant2_reference,
                variant2_alternate,
            ),
            audit_orientations(
                altref_sequence,
                altalt_sequence,
                variant2_reference,
                variant2_alternate,
            ),
            audit_orientations(
                refalt_sequence,
                altalt_sequence,
                variant1_reference,
                variant1_alternate,
            ),
        )
        common = set.intersection(*transitions)
        require(
            len(common) == 1,
            f"variant-pair four-state geometry is unresolved: {pair_id}",
        )
        orientation = next(iter(common))
        require(
            declared_valid is True and declared_orientation == orientation,
            f"variant-pair generated geometry fields disagree: {pair_id}",
        )
        released_records.add(
            (
                str(variant1).strip().replace("chr:", "chr"),
                str(variant2).strip().replace("chr:", "chr"),
                sequence,
                altref_sequence,
                refalt_sequence,
                altalt_sequence,
                orientation,
            )
        )
    workbook = openpyxl.load_workbook(
        DATA_ROOT / "source/41586_2026_10121_MOESM9_ESM.xlsx",
        read_only=True,
        data_only=True,
    )
    sheet_name = "S18.Variant Pair Oligos"
    require(sheet_name in workbook.sheetnames, "pair worksheet is missing")
    sheet = workbook[sheet_name]
    header = [
        cell.value for cell in next(sheet.iter_rows(min_row=2, max_row=2))
    ]
    require(
        header
        == [
            "Variant 1",
            "Variant 2",
            "Distance",
            "Center Variant",
            "Window",
            "Diplotype",
            "Oligo",
        ],
        "pair worksheet header changed",
    )
    source_designs: dict[tuple[str, ...], dict[str, str]] = {}
    source_rows = 0
    for values in sheet.iter_rows(min_row=3, values_only=True):
        if all(value is None for value in values):
            continue
        require(
            len(values) == 7 and all(value is not None for value in values),
            "incomplete pair workbook row",
        )
        key = (
            str(values[0]).strip().replace("chr:", "chr"),
            str(values[1]).strip().replace("chr:", "chr"),
            str(values[3]).strip().lower(),
            str(values[4]).strip().lower(),
        )
        state = str(values[5]).strip().upper()
        sequence = str(values[6]).strip().upper()
        require(
            state in {"RR", "AR", "RA", "AA"}
            and sequence
            and set(sequence) <= set("ACGT"),
            "invalid independent pair workbook row",
        )
        states = source_designs.setdefault(key, {})
        require(state not in states, f"duplicate pair state: {key}/{state}")
        states[state] = sequence
        source_rows += 1
    source_records = set()
    source_orientation_counts = Counter()
    for key, states in source_designs.items():
        require(set(states) == {"RR", "AR", "RA", "AA"}, "incomplete pair design")
        variant1_reference, variant1_alternate = audit_variant_alleles(key[0])
        variant2_reference, variant2_alternate = audit_variant_alleles(key[1])
        transitions = (
            audit_orientations(
                states["RR"],
                states["AR"],
                variant1_reference,
                variant1_alternate,
            ),
            audit_orientations(
                states["RR"],
                states["RA"],
                variant2_reference,
                variant2_alternate,
            ),
            audit_orientations(
                states["AR"],
                states["AA"],
                variant2_reference,
                variant2_alternate,
            ),
            audit_orientations(
                states["RA"],
                states["AA"],
                variant1_reference,
                variant1_alternate,
            ),
        )
        common = set.intersection(*transitions)
        require(
            len(common) == 1,
            f"independent pair source geometry is unresolved: {key}",
        )
        orientation = next(iter(common))
        source_orientation_counts[orientation] += 1
        source_records.add(
            (
                key[0],
                key[1],
                states["RR"],
                states["AR"],
                states["RA"],
                states["AA"],
                orientation,
            )
        )
    geometry = dataset["sequence_geometry"]
    require(
        source_rows == 35_616
        and len(designs) == dataset.get("measured_designs")
        and released_records <= source_records
        and len(source_designs) == geometry.get("valid_four_state_cycles")
        and dict(sorted(source_orientation_counts.items()))
        == geometry.get("orientation_counts"),
        "independently reconstructed variant-pair geometry differs "
        "from manifest",
    )


def verify_saturation_geometry(
    constructs: dict[str, tuple[Any, ...]],
    dataset: dict[str, Any],
    row_counts: Counter,
) -> None:
    baselines = {}
    for pair_id, record in constructs.items():
        (
            background_id,
            sequence,
            mutation_position,
            mutation_base,
            mutation_code,
            declared_valid,
        ) = record
        require(
            declared_valid is True,
            f"saturation generated geometry flag is false: {pair_id}",
        )
        if mutation_code != "m0":
            continue
        require(
            background_id not in baselines,
            f"duplicate saturation m0 baseline: {background_id}",
        )
        baselines[background_id] = sequence
        require(
            1 <= mutation_position <= len(sequence)
            and isinstance(mutation_base, str)
            and mutation_base,
            f"invalid focal metadata on saturation m0 baseline: {pair_id}",
        )
    require(
        set(record[0] for record in constructs.values()) == set(baselines),
        "saturation background lacks exactly one m0 baseline",
    )
    mutation_pattern = re.compile(r"m([ACGT])([1-9][0-9]*)([ACGT])")
    for pair_id, record in constructs.items():
        (
            background_id,
            sequence,
            mutation_position,
            mutation_base,
            mutation_code,
            _,
        ) = record
        if mutation_code == "m0":
            continue
        match = mutation_pattern.fullmatch(mutation_code)
        require(
            match is not None,
            f"invalid saturation mutation code: {pair_id}/{mutation_code}",
        )
        reference, code_position, alternate = match.groups()
        code_position = int(code_position)
        baseline = baselines[background_id]
        require(
            mutation_position == code_position
            and mutation_base == alternate
            and reference != alternate
            and len(sequence) == len(baseline),
            f"saturation mutation code/position/base disagree: {pair_id}",
        )
        differences = [
            index
            for index, (baseline_base, mutated_base) in enumerate(
                zip(baseline, sequence),
                start=1,
            )
            if baseline_base != mutated_base
        ]
        require(
            differences == [code_position]
            and baseline[code_position - 1] == reference
            and sequence[code_position - 1] == alternate,
            f"saturation sequence change disagrees with code: {pair_id}",
        )
    source_records = {}
    source_path = DATA_ROOT / "source/satmut_sequences.txt.gz"
    with gzip.open(source_path, "rt", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle, delimiter="\t")
        require(
            reader.fieldnames
            == ["sequence", "mut_pos", "mut_base", "final_id", "final_lsid"],
            "saturation sequence source header changed",
        )
        for row in reader:
            final_id = (
                row["final_id"]
                .replace("4763691", "4763491")
                .replace("ALT", "Alt")
                .replace("6:41924998:C:G:A:wC", "6:41924998:C:G:A:wX")
                .replace("6:41924998:C:G:R:wC", "6:41924998:C:G:R:wX")
            )
            background_id, mutation_code = final_id.rsplit(":", 1)
            source_record = (
                background_id,
                row["sequence"],
                row["mut_pos"],
                row["mut_base"],
                mutation_code,
            )
            require(
                final_id not in source_records
                or source_records[final_id] == source_record,
                f"inconsistent duplicate saturation source ID: {final_id}",
            )
            source_records[final_id] = source_record
    source_baselines = {}
    for final_id, source_record in source_records.items():
        background_id, sequence, position, mutation_base, mutation_code = (
            source_record
        )
        require(sequence and set(sequence) <= set("ACGT"), "invalid source sequence")
        if mutation_code == "m0":
            require(
                position in {"", "NA"} and mutation_base in {"", "NA"},
                f"saturation source m0 carries edit metadata: {final_id}",
            )
            require(
                background_id not in source_baselines,
                f"duplicate saturation source baseline: {background_id}",
            )
            source_baselines[background_id] = sequence
    require(
        {record[0] for record in source_records.values()}
        == set(source_baselines),
        "saturation source background lacks one m0 baseline",
    )
    for final_id, source_record in source_records.items():
        background_id, sequence, position, mutation_base, mutation_code = (
            source_record
        )
        if mutation_code == "m0":
            continue
        match = mutation_pattern.fullmatch(mutation_code)
        require(
            match is not None,
            f"invalid saturation source mutation code: {final_id}",
        )
        reference, code_position, alternate = match.groups()
        code_position = int(code_position)
        baseline = source_baselines[background_id]
        differences = [
            index
            for index, (baseline_base, mutated_base) in enumerate(
                zip(baseline, sequence),
                start=1,
            )
            if baseline_base != mutated_base
        ]
        require(
            int(position) == code_position
            and mutation_base == alternate
            and reference != alternate
            and len(sequence) == len(baseline)
            and differences == [code_position]
            and baseline[code_position - 1] == reference
            and sequence[code_position - 1] == alternate,
            f"saturation source edit geometry disagrees: {final_id}",
        )
    for pair_id, record in constructs.items():
        require(
            pair_id in source_records,
            f"released saturation construct is absent from source: {pair_id}",
        )
        source_record = source_records[pair_id]
        require(
            record[0] == source_record[0]
            and record[1] == source_record[1]
            and record[4] == source_record[4]
            and (
                record[4] == "m0"
                or (
                    record[2] == int(source_record[2])
                    and record[3] == source_record[3]
                )
            ),
            f"released saturation geometry differs from source: {pair_id}",
        )
    geometry = dataset["sequence_geometry"]
    require(
        row_counts["nonbaseline"] == geometry.get("nonbaseline_rows_checked")
        and row_counts["nonbaseline_matching"]
        == geometry.get("nonbaseline_rows_matching_mutation")
        and row_counts["baseline"] == geometry.get("baseline_rows")
        and row_counts["baseline_metadata_mismatch"]
        == geometry.get("baseline_rows_where_mut_base_is_metadata_not_sequence"),
        "independently reconstructed saturation row geometry differs "
        "from manifest",
    )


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
                "ref",
                "ref_activity",
                "alt",
                "variant",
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
                "source_index",
                "center_variant",
                "sequence_geometry_valid",
                "sequence_orientation",
                "variant1",
                "variant2",
                "window",
            }
        )
    else:
        columns.update(
            {
                "activity",
                "baseline_activity",
                "is_indel",
                "log2_skew",
                "mutation_base",
                "mutation_code",
                "mutation_position",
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
    mpra_designs: set[tuple[str, str, str, str, str]] = set()
    pair_designs: dict[str, tuple[Any, ...]] = {}
    pair_source_rows: dict[int, tuple[str, ...]] = {}
    saturation_constructs: dict[str, tuple[Any, ...]] = {}
    saturation_row_counts = Counter()
    sequence_pattern = "^[ACGTN]+$" if name == "mpra" else "^[ACGT]+$"
    for partition, record in dataset["partitions"].items():
        path = safe_output_path(record["path"])
        partition_rows = 0
        observed_cell_lines = set()
        partition_pair_ids = set()
        partition_variant_pair_groups = set()
        partition_variant_components = set()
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
                mpra_designs.update(
                    zip(
                        batch.column("variant").to_pylist(),
                        batch.column("ref").to_pylist(),
                        batch.column("alt").to_pylist(),
                        batch.column("sequence").to_pylist(),
                        batch.column("alt_sequence").to_pylist(),
                        strict=True,
                    )
                )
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
                partition_pair_ids.update(
                    batch.column("pair_id").to_pylist()
                )
                partition_variant_pair_groups.update(
                    batch.column("variant_pair_group_id").to_pylist()
                )
                partition_variant_components.update(
                    batch.column("component_id").to_pylist()
                )
                pair_columns = [
                    batch.column(column).to_pylist()
                    for column in (
                        "source_index",
                        "pair_id",
                        "ordered_variant_pair_id",
                        "variant_pair_group_id",
                        "component_id",
                        "variant1",
                        "variant2",
                        "center_variant",
                        "window",
                        "sequence",
                        "altref_sequence",
                        "refalt_sequence",
                        "altalt_sequence",
                        "sequence_orientation",
                        "sequence_geometry_valid",
                    )
                ]
                for values in zip(*pair_columns, strict=True):
                    (
                        source_index,
                        pair_id,
                        ordered_pair_id,
                        variant_pair_group_id,
                        component_id,
                        variant1,
                        variant2,
                        center_variant,
                        window,
                        *geometry_tail,
                    ) = values
                    require(
                        source_index not in pair_source_rows,
                        f"duplicate variant-pair source index: {source_index}",
                    )
                    pair_source_rows[source_index] = (
                        pair_id,
                        ordered_pair_id,
                        variant_pair_group_id,
                        component_id,
                        variant1,
                        variant2,
                        center_variant,
                        window,
                    )
                    geometry = (
                        variant1,
                        variant2,
                        *geometry_tail,
                    )
                    geometry = tuple(geometry)
                    require(
                        pair_id not in pair_designs
                        or pair_designs[pair_id] == geometry,
                        f"inconsistent variant-pair design rows: {pair_id}",
                    )
                    pair_designs[pair_id] = geometry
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
                    f"generated variant-pair geometry flag is false: {partition}",
                )
            else:
                saturation_columns = [
                    batch.column(column).to_pylist()
                    for column in (
                        "pair_id",
                        "background_id",
                        "sequence",
                        "mutation_position",
                        "mutation_base",
                        "mutation_code",
                        "sequence_geometry_valid",
                    )
                ]
                for values in zip(*saturation_columns, strict=True):
                    pair_id, *geometry = values
                    geometry = tuple(geometry)
                    require(
                        pair_id not in saturation_constructs
                        or saturation_constructs[pair_id] == geometry,
                        f"inconsistent saturation construct rows: {pair_id}",
                    )
                    saturation_constructs[pair_id] = geometry
                    (
                        _,
                        sequence,
                        mutation_position,
                        mutation_base,
                        mutation_code,
                        _,
                    ) = geometry
                    require(
                        isinstance(mutation_position, int)
                        and 1 <= mutation_position <= len(sequence),
                        f"saturation position is outside sequence: {pair_id}",
                    )
                    observed_base = sequence[mutation_position - 1]
                    if mutation_code == "m0":
                        saturation_row_counts["baseline"] += 1
                        saturation_row_counts[
                            "baseline_metadata_mismatch"
                        ] += int(observed_base != mutation_base)
                    else:
                        saturation_row_counts["nonbaseline"] += 1
                        saturation_row_counts[
                            "nonbaseline_matching"
                        ] += int(observed_base == mutation_base)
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
                    f"generated saturation geometry flag is false: {partition}",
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
        if name == "variant_pairs":
            require(
                len(partition_pair_ids) == record.get("unique_designs")
                and len(partition_variant_pair_groups)
                == record.get("variant_pair_groups")
                and len(partition_variant_components)
                == record.get("variant_components"),
                f"variant-pair partition grouping counts differ: {partition}",
            )

    require(rows == dataset["rows"], f"dataset row declaration differs: {name}")
    if name == "mpra":
        verify_mpra_geometry(mpra_designs, dataset)
    elif name == "variant_pairs":
        verify_pair_grouping(pair_source_rows, pair_designs, dataset)
        verify_pair_geometry(pair_designs, dataset)
    else:
        verify_saturation_geometry(
            saturation_constructs,
            dataset,
            saturation_row_counts,
        )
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
    validate_sources(manifest=manifest)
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
        rebuilt = build_all(
            rebuilt_root,
            full=include_full,
            manifest=observed,
        )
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
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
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
    mode.add_argument(
        "--full",
        action="store_true",
        help=argparse.SUPPRESS,
    )
    parser.add_argument(
        "--candidate-manifest",
        type=Path,
        help=(
            "reviewed-refresh mode only: verify against this explicit "
            "candidate instead of HEAD:manifest.json"
        ),
    )
    parser.add_argument("--candidate-manifest-sha256")
    args = parser.parse_args()
    require_candidate_mode(
        args.candidate_manifest,
        full=args.full,
        curated_only=args.curated_only,
    )
    with repository_release_lock(recover=True):
        validate_runtime_lock()
        observed = load_manifest(
            args.candidate_manifest,
            args.candidate_manifest_sha256,
        )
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
        selected = (
            f"candidate manifest {args.candidate_manifest}"
            if args.candidate_manifest is not None
            else "committed HEAD manifest"
        )
        message += f" against the {selected}; no assay rows were rebuilt"
    print(message)


if __name__ == "__main__":
    main()
