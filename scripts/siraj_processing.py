from __future__ import annotations

import hashlib
import importlib.metadata
import json
import os
import platform
import re
import subprocess
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import openpyxl
import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from common import (
    arrow_table,
    require,
    schema_record,
    sha256,
    text_sha256,
    write_parquet,
)


ROOT = Path(__file__).resolve().parents[1]
DATA_ROOT = ROOT / "data"
MANIFEST_NAME = "manifest.json"
MANIFEST = ROOT / MANIFEST_NAME
PROCESSING_FILES = (
    "scripts/common.py",
    "scripts/release.py",
    "scripts/siraj_processing.py",
    "scripts/process.py",
)
ENVIRONMENT_NAME = "siraj-processing"
ENVIRONMENT_SPEC = "environment.yml"
ENVIRONMENT_LOCK = "environment-lock-linux-64.txt"

CELL_TYPES = ("A549", "HCT116", "HEPG2", "K562", "SKNSH")
SATURATION_CELL_TYPES = ("HEPG2", "K562")

MPRA_STRING_COLUMNS = (
    "chromosome",
    "variant",
    "allele1",
    "allele2",
    "minor_allele",
    "cohort",
    "method",
    "trait",
    "region",
    "vep.most_severe",
    "vep.gene_most_severe",
    "lof",
    "type",
    "ID",
    "cell_type",
    "library",
    "indexVar",
    "cs_uid",
    "variant_hg38",
    "tissue",
    "gene",
    "group",
    "system",
    "consequence",
    "consequence2",
)
MPRA_BOOLEAN_COLUMNS = (
    "active",
    "emVar",
    "active_any",
    "emVar_any",
    "emVar_all",
    "CRE_and_mpra_any",
    "CRE_and_active_any",
    "CRE_and_mpra_all",
    "non_promoter",
    "fp",
    "fp_padded_5",
    "footprints_mpra_any",
    "footprints_mpra_all",
    "no_CRE_yes_mpra_any",
    "no_CRE_yes_mpra_all",
    "no_footprints_yes_mpra_any",
    "no_footprints_yes_mpra_all",
    "yes_CRE_no_mpra_any",
    "no_CRE_yes_active_any",
    "promoters_mpra_any",
    "promoters_mpra_all",
)
MPRA_INTEGER_COLUMNS = (
    "cs_id",
    "position",
    "read_thresh",
    "best_library",
    "coding",
    "UTR5",
    "UTR3",
    "conserved",
    "promoter",
    "intron",
    "DHS",
    "K27ac_1",
    "K27ac_2",
    "DHS_Roadmap",
    "DHS_Meuleman",
    "DHS_Domcke",
    "DHS_Corces",
    "DHS_Buen",
    "DHS_Calderon",
    "DHS_ChipAtlas",
    "CRE_Roadmap",
    "CRE_Meuleman",
    "CRE_Domcke",
    "CRE_Corces",
    "CRE_Buen",
    "CRE_Calderon",
    "CRE_ChipAtlas",
    "CRE",
    "footprints",
    "footprints_padded_5",
)
MPRA_FLOAT_COLUMNS = (
    "maf",
    "beta_marginal",
    "se_marginal",
    "chisq_marginal",
    "pip",
    "beta_posterior",
    "sd_posterior",
    "cs_log10bf",
    "cs_avg_r2",
    "cs_min_r2",
    "cs_n",
    "A_Ctrl_Mean",
    "A_Exp_Mean",
    "A_log2FC",
    "A_log2FC_SE",
    "A_logPadj_BF",
    "B_Ctrl_Mean",
    "B_Exp_Mean",
    "B_log2FC",
    "B_log2FC_SE",
    "B_logPadj_BF",
    "log2Skew",
    "Skew_SE",
    "Skew_logPadj",
    "log2FC",
    "log2FC_SE",
    "logPadj_BF",
    "mean_Plasmid_ref",
    "mean_Plasmid_alt",
    "mean_RNA_ref",
    "mean_RNA_alt",
    "z",
    "gsa",
)

MPRA_KEY = ["variant", "cell_type", "library", "ID"]
MPRA_MEASUREMENT_COLUMNS = [
    *MPRA_KEY,
    "variant_hg38",
    "A_log2FC",
    "A_log2FC_SE",
    "B_log2FC",
    "B_log2FC_SE",
    "log2Skew",
    "Skew_SE",
    "Skew_logPadj",
    "read_thresh",
    "best_library",
    "active",
    "emVar",
    "allele1_sequence",
    "allele2_sequence",
]
MPRA_DERIVED_PUBLIC_COLUMNS = {
    "measurement_id",
    "measurement_context_count",
    "is_measurement_representative",
    "reference_allele",
    "alternate_allele",
}
MPRA_PUBLIC_COLUMNS = [
    "source_index",
    "measurement_id",
    "measurement_context_count",
    "is_measurement_representative",
    "allele1_sequence",
    "allele2_sequence",
    "emVar",
    "log2Skew",
    "Skew_SE",
    "cell_type",
    "variant",
    "variant_hg38",
    "reference_allele",
    "alternate_allele",
    "ID",
    "library",
    "A_log2FC",
    "A_log2FC_SE",
    "B_log2FC",
    "B_log2FC_SE",
    "Skew_logPadj",
    "active",
    "cohort",
    "trait",
    "region",
    "tissue",
    "gene",
    "indexVar",
    "cs_uid",
    "pip",
    "type",
]
MPRA_PUBLIC_RENAME = {
    "measurement_id": "pair_id",
    "allele1_sequence": "sequence",
    "allele2_sequence": "alt_sequence",
    "emVar": "label",
    "log2Skew": "log2_skew",
    "Skew_SE": "log2_skew_se",
    "cell_type": "cell_line",
    "variant_hg38": "hg38_variant",
    "reference_allele": "ref",
    "alternate_allele": "alt",
    "ID": "assay_id",
    "A_log2FC": "ref_activity",
    "A_log2FC_SE": "ref_activity_se",
    "B_log2FC": "alt_activity",
    "B_log2FC_SE": "alt_activity_se",
    "Skew_logPadj": "log2_skew_log_padj",
    "active": "is_active",
    "indexVar": "index_variant",
    "cs_uid": "credible_set_id",
    "type": "context_type",
}
PAIR_PUBLIC_COLUMNS = [
    "source_index",
    "design_id",
    "ordered_variant_pair_id",
    "variant_pair_group_id",
    "component_id",
    "rr_sequence",
    "ar_sequence",
    "ra_sequence",
    "aa_sequence",
    "int_emVar",
    "int_log2Skew",
    "int_log2SkewSE",
    "cell_type",
    "v1",
    "v2",
    "center_var",
    "window",
    "distance",
    "library",
    "sequence_orientation",
    "sequence_geometry_valid",
    "refref_Log2FC",
    "altref_Log2FC",
    "refalt_Log2FC",
    "altalt_Log2FC",
    "refref_Log2FC_SE",
    "altref_Log2FC_SE",
    "refalt_Log2FC_SE",
    "altalt_Log2FC_SE",
    "altref_log2Skew",
    "refalt_log2Skew",
    "altalt_log2Skew",
    "altref_log2SkewSE",
    "refalt_log2SkewSE",
    "altalt_log2SkewSE",
    "int_log2Skew_padj",
    "refref_active",
    "altref_active",
    "refalt_active",
    "altalt_active",
    "altref_emVar",
    "refalt_emVar",
    "altalt_emVar",
    "any_active",
    "any_emVar",
]
PAIR_PUBLIC_RENAME = {
    "design_id": "pair_id",
    "rr_sequence": "sequence",
    "ar_sequence": "altref_sequence",
    "ra_sequence": "refalt_sequence",
    "aa_sequence": "altalt_sequence",
    "int_emVar": "label",
    "int_log2Skew": "interaction_log2_skew",
    "int_log2SkewSE": "interaction_log2_skew_se",
    "cell_type": "cell_line",
    "v1": "variant1",
    "v2": "variant2",
    "center_var": "center_variant",
    "refref_Log2FC": "refref_activity",
    "altref_Log2FC": "altref_activity",
    "refalt_Log2FC": "refalt_activity",
    "altalt_Log2FC": "altalt_activity",
    "refref_Log2FC_SE": "refref_activity_se",
    "altref_Log2FC_SE": "altref_activity_se",
    "refalt_Log2FC_SE": "refalt_activity_se",
    "altalt_Log2FC_SE": "altalt_activity_se",
    "altref_log2Skew": "altref_log2_skew",
    "refalt_log2Skew": "refalt_log2_skew",
    "altalt_log2Skew": "altalt_log2_skew",
    "altref_log2SkewSE": "altref_log2_skew_se",
    "refalt_log2SkewSE": "refalt_log2_skew_se",
    "altalt_log2SkewSE": "altalt_log2_skew_se",
    "int_log2Skew_padj": "interaction_log2_skew_padj",
    "refref_active": "refref_is_active",
    "altref_active": "altref_is_active",
    "refalt_active": "refalt_is_active",
    "altalt_active": "altalt_is_active",
    "altref_emVar": "altref_label",
    "refalt_emVar": "refalt_label",
    "altalt_emVar": "altalt_label",
    "any_emVar": "any_emvar",
}
SATURATION_PUBLIC_COLUMNS = [
    "source_index",
    "ID",
    "sequence",
    "log2Skew",
    "log2Skew_SE",
    "cell_type",
    "sat_ref_parent",
    "sat_ref",
    "allele",
    "var1",
    "var2",
    "centervar",
    "window",
    "chr",
    "pos",
    "ref",
    "alt",
    "ref2",
    "alt2",
    "mut_pos",
    "mut_base",
    "is_haplo",
    "oligomut",
    "indel",
    "DNA_mean",
    "log2FC",
    "log2FC_SE",
    "padj",
    "var1_emVar",
    "var2_emVar",
    "is_var1",
    "is_var2",
    "var_emVar",
    "log2FC_baseline",
    "log2FC_SE_baseline",
    "post_log2Skew",
    "post_log2FC",
    "log2Skew_fdr",
    "sequence_geometry_valid",
]
SATURATION_PUBLIC_RENAME = {
    "ID": "pair_id",
    "log2Skew": "log2_skew",
    "log2Skew_SE": "log2_skew_se",
    "cell_type": "cell_line",
    "sat_ref_parent": "parent_context_id",
    "sat_ref": "background_id",
    "var1": "variant1",
    "var2": "variant2",
    "centervar": "center_variant",
    "chr": "chrom",
    "ref2": "variant2_ref",
    "alt2": "variant2_alt",
    "mut_pos": "mutation_position",
    "mut_base": "mutation_base",
    "is_haplo": "is_haplotype",
    "oligomut": "mutation_code",
    "indel": "is_indel",
    "DNA_mean": "dna_mean",
    "log2FC": "activity",
    "log2FC_SE": "activity_se",
    "padj": "activity_padj",
    "var1_emVar": "variant1_is_emvar",
    "var2_emVar": "variant2_is_emvar",
    "is_var1": "is_variant1",
    "is_var2": "is_variant2",
    "var_emVar": "emvar_variant",
    "log2FC_baseline": "baseline_activity",
    "log2FC_SE_baseline": "baseline_activity_se",
    "post_log2Skew": "posterior_log2_skew",
    "post_log2FC": "posterior_activity",
    "log2Skew_fdr": "log2_skew_fdr",
}

EXPECTED_ROWS = {
    "mpra": 2_720_352,
    "variant_pairs": 33_820,
    "saturation": 454_092,
}
ASSAY_CONTRACTS = {
    "mpra": {
        "sequence_columns": [
            {
                "name": "sequence",
                "source": (
                    "Nature Supplementary Table 2 allele-1 designed insert"
                ),
            },
            {
                "name": "alt_sequence",
                "source": (
                    "Nature Supplementary Table 2 allele-2 designed insert"
                ),
            },
        ],
        "target_columns": {
            "primary": ["log2_skew", "label"],
            "auxiliary": [
                "log2_skew_se",
                "log2_skew_log_padj",
                "ref_activity",
                "ref_activity_se",
                "alt_activity",
                "alt_activity_se",
                "is_active",
            ],
        },
        "access_partition": {
            "column": "cell_line",
            "kind": "physical_access_partition",
            "is_machine_learning_split": False,
        },
        "grouping_ids": [
            {
                "column": "pair_id",
                "unit": (
                    "assay measurement (variant, cell_line, library, assay_id)"
                ),
            },
            {
                "column": "variant",
                "unit": "stronger variant-held-out grouping",
            },
        ],
        "evaluation_status": {
            "known": [
                "published_assay_targets",
                "published_cell_line_access_partitions",
            ],
            "unknown": [
                "official_ml_split",
                "official_evaluation_metric",
            ],
            "official_ml_split": None,
            "official_evaluation_metric": None,
        },
        "coordinate_limitations": [
            (
                "source-intended genomic coordinates are hg19/GRCh37; "
                "upstream documentation supplies this assembly intent, but "
                "cohort-wide coordinates were not independently revalidated "
                "locally"
            ),
            (
                "variant_hg38 (published as hg38_variant) is source-provided "
                "lifted metadata and was not locally re-derived or "
                "independently revalidated"
            ),
        ],
    },
    "variant_pairs": {
        "sequence_columns": [
            {
                "name": "sequence",
                "source": "Nature Supplementary Table 18 RR designed insert",
            },
            {
                "name": "altref_sequence",
                "source": "Nature Supplementary Table 18 AR designed insert",
            },
            {
                "name": "refalt_sequence",
                "source": "Nature Supplementary Table 18 RA designed insert",
            },
            {
                "name": "altalt_sequence",
                "source": "Nature Supplementary Table 18 AA designed insert",
            },
        ],
        "target_columns": {
            "primary": ["interaction_log2_skew", "label"],
            "auxiliary": [
                "interaction_log2_skew_se",
                "interaction_log2_skew_padj",
                "altref_log2_skew",
                "refalt_log2_skew",
                "altalt_log2_skew",
                "altref_log2_skew_se",
                "refalt_log2_skew_se",
                "altalt_log2_skew_se",
                "refref_activity",
                "altref_activity",
                "refalt_activity",
                "altalt_activity",
                "refref_is_active",
                "altref_is_active",
                "refalt_is_active",
                "altalt_is_active",
                "altref_label",
                "refalt_label",
                "altalt_label",
                "any_active",
                "any_emvar",
            ],
        },
        "access_partition": {
            "column": "cell_line",
            "kind": "physical_access_partition",
            "is_machine_learning_split": False,
        },
        "grouping_ids": [
            {
                "column": "pair_id",
                "unit": (
                    "design (variant1, variant2, center_variant, window); "
                    "keep together across cell lines and libraries"
                ),
            },
            {
                "column": "ordered_variant_pair_id",
                "unit": (
                    "ordered biological pair (variant1, variant2), "
                    "independent of center, window, cell line, and library"
                ),
            },
            {
                "column": "variant_pair_group_id",
                "unit": (
                    "canonical unordered biological pair {variant1, "
                    "variant2}; minimum pair-held-out evaluation group"
                ),
            },
            {
                "column": "component_id",
                "unit": (
                    "connected component of the unordered variant graph; "
                    "strict variant-disjoint evaluation group"
                ),
            },
        ],
        "evaluation_status": {
            "known": [
                "published_assay_targets",
                "published_cell_line_access_partitions",
            ],
            "unknown": [
                "official_ml_split",
                "official_evaluation_metric",
            ],
            "official_ml_split": None,
            "official_evaluation_metric": None,
        },
        "coordinate_limitations": [
            (
                "variant1 and variant2 are source-intended hg19/GRCh37 "
                "design coordinates; upstream documents the assembly intent, "
                "but cohort-wide coordinates were not independently "
                "revalidated locally"
            ),
            (
                "distance is source-released design metadata and is not "
                "recomputed from locally revalidated loci"
            ),
        ],
    },
    "saturation": {
        "sequence_columns": [
            {
                "name": "sequence",
                "source": "exact construct sequence from satmut_sequences.txt.gz",
            },
        ],
        "target_columns": {
            "primary": ["log2_skew"],
            "auxiliary": [
                "log2_skew_se",
                "log2_skew_fdr",
                "activity",
                "activity_se",
                "activity_padj",
                "baseline_activity",
                "baseline_activity_se",
                "posterior_log2_skew",
                "posterior_activity",
            ],
        },
        "access_partition": {
            "column": "cell_line",
            "kind": "physical_access_partition",
            "is_machine_learning_split": False,
        },
        "grouping_ids": [
            {
                "column": "parent_context_id",
                "unit": "mutation family for family-held-out evaluation",
            },
            {
                "column": "background_id",
                "unit": "exact assayed allele/window background",
            },
            {
                "column": "pair_id",
                "unit": "exact construct repeated across cell lines",
            },
        ],
        "evaluation_status": {
            "known": [
                "published_assay_targets",
                "published_cell_line_access_partitions",
            ],
            "unknown": [
                "official_ml_split",
                "official_evaluation_metric",
            ],
            "official_ml_split": None,
            "official_evaluation_metric": None,
        },
        "coordinate_limitations": [
            (
                "chrom, pos, variant1, and variant2 are source-intended "
                "hg19/GRCh37 coordinates; upstream documents the assembly "
                "intent, but cohort-wide coordinates were not independently "
                "revalidated locally"
            ),
            (
                "pos is not an oligo index; mutation_position is one-based "
                "inside sequence and is focal metadata on m0 baselines"
            ),
        ],
    },
}
ADAPTER_LENGTH = 15
FORWARD_PRIMER = "GCCAGAACATTTCTCTGGCCTAACTGGCCGCTTGACG"
REVERSE_PRIMER = (
    "CCGACTAGCTTGGCCGCCGACGCTCTTCCGATCT"
    "(N1:25252525)(N1)(N1)(N1)(N1)(N1)(N1)(N1)(N1)(N1)"
    "(N1)(N1)(N1)(N1)(N1)(N1)(N1)(N1)(N1)(N1)"
    "TCTAGAGGTTCGTCGACGCGATCGCAGGAGCCGCAGTG"
)
FIVE_PRIME_ADAPTER = FORWARD_PRIMER[-ADAPTER_LENGTH:]
THREE_PRIME_ADAPTER = "GCAGGAGCCGCAGTG".translate(
    str.maketrans("ACGT", "TGCA")
)[::-1]


def file_identity(path: Path) -> dict[str, Any]:
    require(path.is_file(), f"missing provenance file: {path}")
    return {
        "bytes": path.stat().st_size,
        "sha256": sha256(path),
    }


def committed_manifest_bytes() -> bytes:
    result = subprocess.run(
        ["git", "-C", str(ROOT), "show", f"HEAD:{MANIFEST_NAME}"],
        check=True,
        capture_output=True,
        timeout=30,
    )
    require(result.stdout, f"HEAD:{MANIFEST_NAME} is empty")
    return result.stdout


def candidate_manifest_path(path: Path) -> Path:
    candidate = path.expanduser().absolute()
    require(
        candidate.resolve(strict=False) != MANIFEST.resolve(),
        "candidate manifest must not be the working-tree manifest.json",
    )
    require(
        not candidate.is_symlink(),
        f"candidate manifest must not be a symlink: {candidate}",
    )
    return candidate


def load_manifest(
    candidate_manifest: Path | None = None,
    candidate_manifest_sha256: str | None = None,
) -> dict[str, Any]:
    require(
        candidate_manifest is not None
        or candidate_manifest_sha256 is None,
        "candidate manifest digest requires --candidate-manifest",
    )
    if candidate_manifest is None:
        require(MANIFEST.is_file(), f"missing {MANIFEST_NAME}")
        committed = committed_manifest_bytes()
        require(
            MANIFEST.read_bytes() == committed,
            "working-tree manifest.json differs from HEAD:manifest.json; "
            "normal operations require byte equality. Use the explicit "
            "--candidate-manifest refresh workflow for reviewed changes",
        )
        payload = committed
    else:
        candidate = candidate_manifest_path(candidate_manifest)
        require(
            candidate.is_file(),
            f"missing candidate manifest: {candidate}",
        )
        payload = candidate.read_bytes()
        if candidate_manifest_sha256 is not None:
            require(
                re.fullmatch(r"[0-9a-f]{64}", candidate_manifest_sha256)
                is not None,
                "invalid candidate manifest SHA-256",
            )
            observed_sha256 = hashlib.sha256(payload).hexdigest()
            require(
                observed_sha256 == candidate_manifest_sha256,
                "candidate manifest SHA-256 changed: "
                f"expected {candidate_manifest_sha256}, "
                f"observed {observed_sha256}",
            )
    manifest = json.loads(payload.decode("utf-8"))
    require(
        manifest.get("manifest_version") == 3,
        "unsupported unified manifest version",
    )
    require(
        {"sources", "outputs", "contracts"} <= set(manifest),
        "unified manifest sections are incomplete",
    )
    sources = manifest["sources"]
    require(
        isinstance(sources.get("assets"), dict)
        and isinstance(sources.get("extracted_members"), dict),
        "invalid source manifest sections",
    )
    for name, record in sources["assets"].items():
        require(
            {"bytes", "download_path", "sha256", "url"} <= set(record),
            f"incomplete source asset record: {name}",
        )
        for field in ("download_path", "source_path"):
            if field not in record:
                continue
            path = Path(record[field])
            require(
                not path.is_absolute() and ".." not in path.parts,
                f"unsafe source manifest path: {path}",
            )
        require(
            isinstance(record["bytes"], int)
            and record["bytes"] > 0
            and len(record["sha256"]) == 64,
            f"invalid source asset identity: {name}",
        )
    for name, record in sources["extracted_members"].items():
        require(
            {"archive", "bytes", "member", "sha256", "source_path"}
            <= set(record),
            f"incomplete extracted-member record: {name}",
        )
        require(
            record["archive"] in sources["assets"],
            f"unknown source archive: {record['archive']}",
        )
        path = Path(record["source_path"])
        require(
            not path.is_absolute() and ".." not in path.parts,
            f"unsafe extracted source path: {path}",
        )
        require(
            isinstance(record["bytes"], int)
            and record["bytes"] > 0
            and len(record["sha256"]) == 64,
            f"invalid extracted source identity: {name}",
        )
    return manifest


def source_file_records(
    manifest: dict[str, Any] | None = None,
) -> dict[str, dict[str, Any]]:
    sources = (manifest or load_manifest())["sources"]
    records = {}
    for record in sources["assets"].values():
        if "source_path" in record:
            records[record["source_path"]] = record
    for record in sources["extracted_members"].values():
        require(
            record["source_path"] not in records,
            f"duplicate source path: {record['source_path']}",
        )
        records[record["source_path"]] = record
    return records


def processing_identity() -> dict[str, Any]:
    return {
        "implementation": {
            "entrypoint": "scripts/process.py",
            "files": {
                relative: file_identity(ROOT / relative)
                for relative in PROCESSING_FILES
            },
        },
        "environment": {
            "name": ENVIRONMENT_NAME,
            "platform": "linux-64",
            "spec": {
                "path": ENVIRONMENT_SPEC,
                **file_identity(ROOT / ENVIRONMENT_SPEC),
            },
            "lock": {
                "path": ENVIRONMENT_LOCK,
                "format": "conda-explicit-sha256",
                **file_identity(ROOT / ENVIRONMENT_LOCK),
            },
        },
    }


def validate_runtime_lock() -> dict[str, Any]:
    lock_path = ROOT / ENVIRONMENT_LOCK
    spec_path = ROOT / ENVIRONMENT_SPEC
    require(lock_path.is_file(), f"missing runtime lock: {lock_path}")
    require(spec_path.is_file(), f"missing environment spec: {spec_path}")
    expected_spec_hash = None
    expected_packages = {}
    saw_explicit = False
    for raw_line in lock_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if line.startswith("# environment.yml sha256: "):
            expected_spec_hash = line.rsplit(": ", 1)[1]
        if not line or line.startswith("#"):
            continue
        if line == "@EXPLICIT":
            saw_explicit = True
            continue
        require(saw_explicit, "package appears before @EXPLICIT in runtime lock")
        url, separator, digest = line.partition("#")
        parsed = urlsplit(url)
        parts = Path(parsed.path).parts
        require(
            separator
            and len(digest) == 64
            and len(parts) >= 2,
            f"invalid explicit-lock entry: {line}",
        )
        filename = parts[-1]
        require(
            filename not in expected_packages,
            f"duplicate package filename in runtime lock: {filename}",
        )
        expected_packages[filename] = {
            "sha256": digest,
            "subdir": parts[-2],
        }
    require(saw_explicit and expected_packages, "runtime lock is not explicit")
    require(
        expected_spec_hash == sha256(spec_path),
        "environment.yml differs from the runtime-lock header",
    )
    require(
        platform.system() == "Linux"
        and platform.machine().lower() in {"x86_64", "amd64"},
        "official processing requires the locked linux-64 platform",
    )

    metadata_root = Path(sys.prefix) / "conda-meta"
    require(
        metadata_root.is_dir(),
        "processing must run inside the locked Conda/Mamba environment",
    )
    installed_packages = {}
    installed_versions = {}
    for metadata_path in metadata_root.glob("*.json"):
        record = json.loads(metadata_path.read_text(encoding="utf-8"))
        filename = record.get("fn")
        name = record.get("name")
        require(
            filename
            and name
            and record.get("sha256")
            and record.get("subdir"),
            f"incomplete installed package metadata: {metadata_path}",
        )
        require(
            filename not in installed_packages,
            f"duplicate installed package filename: {filename}",
        )
        installed_packages[filename] = {
            "sha256": record["sha256"],
            "subdir": record["subdir"],
        }
        installed_versions[name] = record["version"]

    missing = sorted(set(expected_packages) - set(installed_packages))
    extra = sorted(set(installed_packages) - set(expected_packages))
    require(
        not missing and not extra,
        "runtime package set differs from the committed lock; "
        f"missing={missing[:5]}, extra={extra[:5]}. "
        "Recreate it with scripts/create_environment.sh --locked",
    )
    mismatched = sorted(
        filename
        for filename, expected in expected_packages.items()
        if installed_packages[filename] != expected
    )
    require(
        not mismatched,
        "runtime package builds or hashes differ from the committed lock: "
        f"{mismatched[:5]}",
    )
    for distribution in ("numpy", "openpyxl", "pandas", "pyarrow"):
        require(
            importlib.metadata.version(distribution)
            == installed_versions[distribution],
            f"imported {distribution} version differs from Conda metadata",
        )
    require(
        ".".join(map(str, sys.version_info[:3]))
        == installed_versions["python"],
        "running Python version differs from the committed lock",
    )
    prefix = Path(sys.prefix).resolve()
    for module in (np, openpyxl, pd, pq):
        require(
            Path(module.__file__).resolve().is_relative_to(prefix),
            f"imported module is outside the locked environment: "
            f"{module.__name__}",
        )
    return {
        "platform": "linux-64",
        "packages": len(expected_packages),
    }


def validate_sources(
    data_root: Path = DATA_ROOT,
    manifest: dict[str, Any] | None = None,
) -> dict[str, dict[str, Any]]:
    observed = {}
    for relative_text, expected in source_file_records(manifest).items():
        relative = Path(relative_text)
        require(
            not relative.is_absolute() and ".." not in relative.parts,
            f"unsafe source path: {relative}",
        )
        path = data_root / relative
        require(path.is_file(), f"missing source file: {path}")
        require(
            path.stat().st_size == expected["bytes"],
            f"{path}: expected {expected['bytes']} bytes",
        )
        digest = sha256(path)
        require(
            digest == expected["sha256"],
            f"{path}: expected sha256 {expected['sha256']}, got {digest}",
        )
        observed[f"data/{relative.as_posix()}"] = {
            "bytes": path.stat().st_size,
            "sha256": digest,
        }
    return observed


def cell_slug(cell_type: str) -> str:
    return cell_type.lower()


def variant_alleles(variant: str) -> tuple[str, str]:
    fields = str(variant).split(":")
    require(
        len(fields) == 4
        and fields[2]
        and fields[3]
        and set(fields[2] + fields[3]) <= set("ACGT"),
        f"invalid variant identifier: {variant}",
    )
    return fields[2], fields[3]


def replacement_matches(
    source: str,
    target: str,
    old: str,
    new: str,
) -> bool:
    start = 0
    while True:
        offset = source.find(old, start)
        if offset < 0:
            return False
        if source[:offset] + new + source[offset + len(old) :] == target:
            return True
        start = offset + 1


def reverse_complement(sequence: str) -> str:
    return sequence.translate(str.maketrans("ACGT", "TGCA"))[::-1]


def replacement_orientations(
    source: str,
    target: str,
    reference: str,
    alternate: str,
) -> set[str]:
    orientations = set()
    if replacement_matches(source, target, reference, alternate):
        orientations.add("direct")
    if replacement_matches(
        source,
        target,
        reverse_complement(reference),
        reverse_complement(alternate),
    ):
        orientations.add("reverse_complement")
    return orientations


def coerce_mpra(frame: pd.DataFrame, first_source_index: int) -> pd.DataFrame:
    expected = {
        *MPRA_STRING_COLUMNS,
        *MPRA_BOOLEAN_COLUMNS,
        *MPRA_INTEGER_COLUMNS,
        *MPRA_FLOAT_COLUMNS,
    }
    require(set(frame.columns) == expected, "MPRA source columns changed")
    for column in MPRA_STRING_COLUMNS:
        frame[column] = frame[column].astype("string")
    for column in MPRA_BOOLEAN_COLUMNS:
        frame[column] = frame[column].astype("boolean")
    for column in MPRA_INTEGER_COLUMNS:
        frame[column] = pd.to_numeric(frame[column]).astype("Int64")
    for column in MPRA_FLOAT_COLUMNS:
        frame[column] = pd.to_numeric(frame[column]).astype("Float64")
    frame.insert(
        0,
        "source_index",
        range(first_source_index, first_source_index + len(frame)),
    )
    return frame


def load_mpra_sequences(workbook_path: Path) -> pd.DataFrame:
    frame = pd.read_excel(
        workbook_path,
        sheet_name="S2.Variant Oligo Seqs",
        header=1,
        dtype="string",
    )
    require(
        list(frame.columns)
        == ["Variant", "Allele 1 Oligo", "Allele 2 Oligo"],
        "MPRA oligo worksheet header changed",
    )
    frame = frame.rename(
        columns={
            "Variant": "variant",
            "Allele 1 Oligo": "allele1_sequence",
            "Allele 2 Oligo": "allele2_sequence",
        }
    )
    require(len(frame) == 365_762, "MPRA oligo row count changed")
    require(frame["variant"].is_unique, "duplicate MPRA oligo variant")
    for column in ("allele1_sequence", "allele2_sequence"):
        frame[column] = frame[column].str.upper()
        require(
            frame[column].str.fullmatch("[ACGTN]+").all(),
            f"invalid MPRA oligo sequence: {column}",
        )
        frame[f"{column}_length"] = frame[column].str.len().astype("int64")
        frame[f"{column}_n_count"] = frame[column].str.count("N").astype("int64")
        frame[f"{column}_is_acgt"] = frame[f"{column}_n_count"].eq(0)
    geometry_valid = []
    for variant, allele1_sequence, allele2_sequence in frame[
        ["variant", "allele1_sequence", "allele2_sequence"]
    ].itertuples(index=False, name=None):
        allele1, allele2 = variant_alleles(variant)
        geometry_valid.append(
            replacement_matches(
                allele1_sequence,
                allele2_sequence,
                allele1,
                allele2,
            )
        )
    require(all(geometry_valid), "MPRA oligo allele geometry changed")
    frame["sequence_geometry_valid"] = True
    return frame


def adapter_metadata(workbook_path: Path) -> dict[str, Any]:
    frame = pd.read_excel(
        workbook_path,
        sheet_name="S31.Primers",
        header=1,
        usecols="A:C",
        dtype="string",
    )
    primers = dict(
        zip(frame["ID"].dropna(), frame["DNA Sequence"].dropna(), strict=True)
    )
    require(
        primers.get("MPRA_v3_F") == FORWARD_PRIMER,
        "official forward primer changed",
    )
    require(
        primers.get("MPRA_v3_20I_R") == REVERSE_PRIMER,
        "official reverse primer changed",
    )
    return {
        "stored_sequence": (
            "designed insert only; synthesis adapters are not present"
        ),
        "synthesized_oligo": (
            "five_prime_adapter + stored_sequence + three_prime_adapter"
        ),
        "adapter_length_each_side": ADAPTER_LENGTH,
        "five_prime_adapter": FIVE_PRIME_ADAPTER,
        "three_prime_adapter": THREE_PRIME_ADAPTER,
        "trim_full_synthesis_sequence": "[15:-15]",
        "source": (
            "Nature Supplementary Table 31, primers MPRA_v3_F and "
            "MPRA_v3_20I_R"
        ),
    }


def build_mpra_public(source: Path, target: Path) -> dict[str, Any]:
    source_columns = list(
        dict.fromkeys(
            [
                column
                for column in MPRA_PUBLIC_COLUMNS
                if column not in MPRA_DERIVED_PUBLIC_COLUMNS
            ]
            + MPRA_MEASUREMENT_COLUMNS
        )
    )
    frame = pd.read_parquet(source, columns=source_columns)
    require(
        frame[MPRA_KEY].notna().all().all(),
        f"MPRA measurement key contains nulls: {source}",
    )
    hashes = pd.util.hash_pandas_object(
        frame[MPRA_MEASUREMENT_COLUMNS], index=False
    )
    check = frame[MPRA_KEY].copy()
    check["_hash"] = hashes
    conflicts = (
        check.groupby(MPRA_KEY, dropna=False)["_hash"].nunique().gt(1)
    )
    require(
        not conflicts.any(),
        f"MPRA measurement columns vary within key: {source}",
    )

    codes, keys = pd.factorize(
        pd.MultiIndex.from_frame(frame[MPRA_KEY]),
        sort=False,
    )
    require((codes >= 0).all(), f"MPRA measurement grouping failed: {source}")
    measurement_ids = np.array(
        [
            "measurement_" + text_sha256("\0".join(key))[:24]
            for key in keys
        ],
        dtype=object,
    )
    require(
        len(set(measurement_ids)) == len(measurement_ids),
        f"MPRA measurement ID collision: {source}",
    )
    context_counts = np.bincount(codes)
    frame["measurement_id"] = measurement_ids[codes]
    frame["measurement_context_count"] = context_counts[codes]
    frame["is_measurement_representative"] = ~pd.Series(
        codes, index=frame.index
    ).duplicated()

    variant = frame["variant"].str.split(":", n=3, expand=True)
    require(variant.shape[1] == 4, f"invalid MPRA variant: {source}")
    frame["chromosome"] = variant[0]
    frame["position"] = pd.to_numeric(variant[1]).astype("int64")
    frame["reference_allele"] = variant[2]
    frame["alternate_allele"] = variant[3]
    public = frame[MPRA_PUBLIC_COLUMNS].rename(columns=MPRA_PUBLIC_RENAME)
    require(len(public) == len(frame), f"MPRA public rows changed: {source}")
    require(
        int(public["is_measurement_representative"].sum()) == len(keys),
        f"MPRA representative count changed: {source}",
    )
    write_parquet(public, target)
    return {
        "bytes": target.stat().st_size,
        "rows": len(public),
        "unique_measurements": len(keys),
        "maximum_measurement_context_count": int(context_counts.max()),
        "sha256": sha256(target),
    }


def selected_public(
    frame: pd.DataFrame,
    columns: list[str],
    rename: dict[str, str],
    key: list[str],
    dataset: str,
) -> pd.DataFrame:
    require(
        not frame.duplicated(key).any(),
        f"duplicate {dataset} public key",
    )
    return frame[columns].rename(columns=rename)


def process_mpra(
    output_root: Path,
    data_root: Path,
    full: bool = False,
) -> dict[str, Any]:
    source = data_root / "source/core_mpra.txt.gz"
    sequences = load_mpra_sequences(
        data_root / "source/41586_2026_10121_MOESM4_ESM.xlsx"
    )
    writers: dict[str, pq.ParquetWriter] = {}
    temporary_paths: dict[str, Path] = {}
    counts = defaultdict(int)
    variants = {cell: set() for cell in CELL_TYPES}
    cohorts = {cell: set() for cell in CELL_TYPES}
    libraries = {cell: set() for cell in CELL_TYPES}
    skew_rows = 0
    skew_nonidentical = 0
    skew_abs_sum = 0.0
    skew_max_abs = 0.0
    skew_log_padj_positive_infinity_rows = 0
    source_index = 0
    try:
        for frame in pd.read_csv(
            source,
            sep="\t",
            chunksize=100_000,
            low_memory=False,
        ):
            frame = coerce_mpra(frame, source_index)
            source_index += len(frame)
            skew_difference = (
                frame["B_log2FC"]
                - frame["A_log2FC"]
                - frame["log2Skew"]
            ).dropna().to_numpy(dtype=float)
            skew_rows += len(skew_difference)
            skew_nonidentical += int(
                (np.abs(skew_difference) > 1e-10).sum()
            )
            skew_abs_sum += float(np.abs(skew_difference).sum())
            skew_max_abs = max(
                skew_max_abs,
                float(np.max(np.abs(skew_difference), initial=0.0)),
            )
            skew_log_padj_positive_infinity_rows += int(
                np.isposinf(
                    frame["Skew_logPadj"].to_numpy(
                        dtype=float,
                        na_value=np.nan,
                    )
                ).sum()
            )
            frame = frame.merge(
                sequences,
                on="variant",
                how="left",
                sort=False,
                validate="many_to_one",
            )
            require(
                frame["allele1_sequence"].notna().all()
                and frame["allele2_sequence"].notna().all(),
                "MPRA row lacks official oligo sequences",
            )
            require(
                set(frame["cell_type"].dropna().unique()) <= set(CELL_TYPES),
                "unexpected MPRA cell type",
            )
            for cell in CELL_TYPES:
                selected = frame.loc[frame["cell_type"] == cell]
                if selected.empty:
                    continue
                path = (
                    output_root
                    / "MPRA"
                    / f"mpra-{cell_slug(cell)}-full.parquet"
                )
                temporary = path.with_suffix(".parquet.tmp")
                table = arrow_table(selected)
                if cell not in writers:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    temporary.unlink(missing_ok=True)
                    writers[cell] = pq.ParquetWriter(
                        temporary,
                        table.schema,
                        compression="zstd",
                        use_dictionary=True,
                        write_statistics=True,
                    )
                    temporary_paths[cell] = temporary
                writers[cell].write_table(table)
                counts[cell] += len(selected)
                variants[cell].update(selected["variant"].dropna().tolist())
                cohorts[cell].update(selected["cohort"].dropna().tolist())
                libraries[cell].update(selected["library"].dropna().tolist())
    finally:
        for writer in writers.values():
            writer.close()
    require(sum(counts.values()) == EXPECTED_ROWS["mpra"], "MPRA row count changed")
    require(
        skew_rows == EXPECTED_ROWS["mpra"]
        and skew_nonidentical == EXPECTED_ROWS["mpra"],
        "full-MPRA skew unexpectedly became a direct activity subtraction",
    )
    require(
        skew_log_padj_positive_infinity_rows == 412,
        "MPRA positive-infinity significance count changed",
    )
    require(set(writers) == set(CELL_TYPES), "MPRA cell partitions changed")
    records = {}
    full_records = {}
    for cell in CELL_TYPES:
        slug = cell_slug(cell)
        full_path = output_root / "MPRA" / f"mpra-{slug}-full.parquet"
        source_path = temporary_paths[cell]
        if full:
            os.replace(source_path, full_path)
            source_path = full_path
        path = output_root / "MPRA" / f"mpra-{slug}.parquet"
        try:
            public = build_mpra_public(source_path, path)
        finally:
            if not full:
                source_path.unlink(missing_ok=True)
        records[slug] = {
            "path": str(path.relative_to(output_root)),
            "rows": counts[cell],
            "unique_variants": len(variants[cell]),
            "cohorts": sorted(cohorts[cell]),
            "libraries": sorted(libraries[cell]),
            **public,
        }
        if full:
            full_records[slug] = {
                "path": str(full_path.relative_to(output_root)),
                "rows": counts[cell],
                "unique_variants": len(variants[cell]),
                "cohorts": sorted(cohorts[cell]),
                "libraries": sorted(libraries[cell]),
                "bytes": full_path.stat().st_size,
                "sha256": sha256(full_path),
            }
    result = {
        "description": (
            "Curated single-variant MPRA association records, partitioned by "
            "cell type with stable measurement grouping."
        ),
        "rows": sum(counts.values()),
        "unique_measurements": sum(
            record["unique_measurements"]
            for name, record in records.items()
            if name != "schema"
        ),
        "unique_variants": len(set().union(*variants.values())),
        "official_oligo_variants": len(sequences),
        "sequence_geometry": {
            "valid_exact_allele_replacements": len(sequences),
            "official_variants_with_n_padding": int(
                (
                    (sequences["allele1_sequence_n_count"] > 0)
                    | (sequences["allele2_sequence_n_count"] > 0)
                ).sum()
            ),
        },
        "measurement_identity": {
            "log2Skew_definition": (
                "published paired-model coefficient; not B_log2FC - A_log2FC"
            ),
            "finite_rows": skew_rows,
            "rows_different_from_direct_subtraction": skew_nonidentical,
            "mean_absolute_direct_subtraction_difference": (
                skew_abs_sum / skew_rows
            ),
            "maximum_absolute_direct_subtraction_difference": skew_max_abs,
            "log2_skew_log_padj_positive_infinity_rows": (
                skew_log_padj_positive_infinity_rows
            ),
        },
        "arrow_schemas": {
            "curated": schema_record(
                output_root / "MPRA/mpra-a549.parquet"
            ),
        },
        "partitions": records,
    }
    if full:
        result["arrow_schemas"]["full"] = schema_record(
            output_root / "MPRA/mpra-a549-full.parquet"
        )
        result["full_partitions"] = full_records
    return result


def normalize_variant(value: Any) -> str:
    return str(value).strip().replace("chr:", "chr")


def pair_key(v1: Any, v2: Any, center: Any, window: Any) -> tuple[str, ...]:
    return (
        normalize_variant(v1),
        normalize_variant(v2),
        str(center).strip().lower(),
        str(window).strip().lower(),
    )


def add_variant_pair_grouping(frame: pd.DataFrame) -> dict[str, int]:
    ordered_pairs = list(zip(frame["_v1"], frame["_v2"], strict=True))
    unique_ordered_pairs = sorted(set(ordered_pairs))
    unordered_pairs = [
        tuple(sorted(pair))
        for pair in ordered_pairs
    ]
    unique_unordered_pairs = sorted(set(unordered_pairs))
    require(
        all(first != second for first, second in unique_unordered_pairs),
        "variant-pair source contains a self-pair",
    )

    ordered_ids = {
        pair: "ordered_pair_" + text_sha256("\0".join(pair))[:24]
        for pair in unique_ordered_pairs
    }
    unordered_ids = {
        pair: "variant_pair_" + text_sha256("\0".join(pair))[:24]
        for pair in unique_unordered_pairs
    }
    require(
        len(set(ordered_ids.values())) == len(ordered_ids)
        and len(set(unordered_ids.values())) == len(unordered_ids),
        "variant-pair grouping ID collision",
    )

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

    component_members: dict[str, list[str]] = defaultdict(list)
    for variant in sorted(parent):
        component_members[find(variant)].append(variant)
    component_ids = {
        root: "component_"
        + text_sha256("\0".join(members))[:24]
        for root, members in component_members.items()
    }
    require(
        len(set(component_ids.values())) == len(component_ids),
        "variant component ID collision",
    )
    variant_components = {
        variant: component_ids[find(variant)]
        for variant in parent
    }
    frame["ordered_variant_pair_id"] = [
        ordered_ids[pair] for pair in ordered_pairs
    ]
    frame["variant_pair_group_id"] = [
        unordered_ids[pair] for pair in unordered_pairs
    ]
    frame["component_id"] = [
        variant_components[first] for first, _ in ordered_pairs
    ]
    require(
        all(
            variant_components[first] == variant_components[second]
            for first, second in ordered_pairs
        ),
        "variant-pair component assignment differs within a pair",
    )
    component_pair_counts = defaultdict(int)
    for pair in unique_unordered_pairs:
        component_pair_counts[variant_components[pair[0]]] += 1
    return {
        "variants": len(parent),
        "ordered_variant_pairs": len(unique_ordered_pairs),
        "variant_pair_groups": len(unique_unordered_pairs),
        "components": len(component_members),
        "largest_component_variants": max(map(len, component_members.values())),
        "largest_component_pairs": max(component_pair_counts.values()),
    }


def load_pair_sequences(workbook_path: Path) -> pd.DataFrame:
    workbook = openpyxl.load_workbook(
        workbook_path, read_only=True, data_only=True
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
    designs: dict[tuple[str, ...], dict[str, str]] = defaultdict(dict)
    row_count = 0
    for values in sheet.iter_rows(min_row=3, values_only=True):
        if all(value is None for value in values):
            continue
        require(
            len(values) == 7 and all(value is not None for value in values),
            "incomplete pair workbook row",
        )
        key = pair_key(values[0], values[1], values[3], values[4])
        state = str(values[5]).strip().upper()
        sequence = str(values[6]).strip().upper()
        require(state in {"RR", "AR", "RA", "AA"}, "invalid pair state")
        require(
            state not in designs[key],
            f"duplicate pair state: {key}/{state}",
        )
        require(sequence and set(sequence) <= set("ACGT"), "invalid pair sequence")
        designs[key][state] = sequence
        row_count += 1
    require(row_count == 35_616, "pair workbook row count changed")
    require(len(designs) == 8_904, "pair workbook design count changed")
    rows = []
    orientation_counts = defaultdict(int)
    for key, states in sorted(designs.items()):
        require(set(states) == {"RR", "AR", "RA", "AA"}, "incomplete pair design")
        variant1_reference, variant1_alternate = variant_alleles(key[0])
        variant2_reference, variant2_alternate = variant_alleles(key[1])
        transition_orientations = (
            replacement_orientations(
                states["RR"],
                states["AR"],
                variant1_reference,
                variant1_alternate,
            ),
            replacement_orientations(
                states["RR"],
                states["RA"],
                variant2_reference,
                variant2_alternate,
            ),
            replacement_orientations(
                states["AR"],
                states["AA"],
                variant2_reference,
                variant2_alternate,
            ),
            replacement_orientations(
                states["RA"],
                states["AA"],
                variant1_reference,
                variant1_alternate,
            ),
        )
        common_orientation = set.intersection(*transition_orientations)
        require(
            len(common_orientation) == 1,
            f"variant-pair sequence geometry is unresolved: {key}",
        )
        orientation = next(iter(common_orientation))
        orientation_counts[orientation] += 1
        rows.append(
            {
                "_v1": key[0],
                "_v2": key[1],
                "_center": key[2],
                "_window": key[3],
                "design_id": "design_" + text_sha256("\0".join(key))[:24],
                "sequence_orientation": orientation,
                "sequence_geometry_valid": True,
                "rr_sequence": states["RR"],
                "ar_sequence": states["AR"],
                "ra_sequence": states["RA"],
                "aa_sequence": states["AA"],
                "rr_sequence_length": len(states["RR"]),
                "ar_sequence_length": len(states["AR"]),
                "ra_sequence_length": len(states["RA"]),
                "aa_sequence_length": len(states["AA"]),
            }
        )
    frame = pd.DataFrame(rows)
    frame.attrs["orientation_counts"] = dict(sorted(orientation_counts.items()))
    return frame


def process_variant_pairs(
    output_root: Path,
    data_root: Path,
    full: bool = False,
) -> dict[str, Any]:
    source = data_root / "source/haplos_master_table.txt.gz"
    frame = pd.read_csv(source, sep="\t", low_memory=False)
    require(len(frame) == EXPECTED_ROWS["variant_pairs"], "pair row count changed")
    frame.insert(0, "source_index", range(len(frame)))
    frame["_v1"] = frame["v1"].map(normalize_variant)
    frame["_v2"] = frame["v2"].map(normalize_variant)
    frame["_center"] = frame["center_var"].str.strip().str.lower()
    frame["_window"] = frame["window"].str.strip().str.lower()
    variant_grouping = add_variant_pair_grouping(frame)
    sequences = load_pair_sequences(
        data_root / "source/41586_2026_10121_MOESM9_ESM.xlsx"
    )
    orientation_counts = sequences.attrs["orientation_counts"]
    frame = frame.merge(
        sequences,
        on=["_v1", "_v2", "_center", "_window"],
        how="left",
        validate="many_to_one",
    )
    require(frame["design_id"].notna().all(), "unmatched pair sequence design")
    frame = frame.drop(columns=["_v1", "_v2", "_center", "_window"])
    measured_designs = frame.drop_duplicates("design_id")
    sequence_columns = [
        "rr_sequence",
        "ar_sequence",
        "ra_sequence",
        "aa_sequence",
    ]
    sequence_cycle_counts = measured_designs.groupby(
        sequence_columns,
        dropna=False,
    )["design_id"].nunique()
    sequence_cycle_groups = measured_designs.groupby(
        sequence_columns,
        dropna=False,
    )["variant_pair_group_id"].nunique()
    require(
        int(sequence_cycle_groups.max()) == 1,
        "identical four-state designs cross biological variant-pair groups",
    )
    variant_grouping.update(
        {
            "identical_four_state_cycle_groups": int(
                (sequence_cycle_counts > 1).sum()
            ),
            "designs_in_identical_four_state_cycle_groups": int(
                sequence_cycle_counts[sequence_cycle_counts > 1].sum()
            ),
        }
    )
    interaction_error = (
        frame["int_log2Skew"]
        - frame["altalt_log2Skew"]
        + frame["altref_log2Skew"]
        + frame["refalt_log2Skew"]
    )
    maximum_interaction_error = float(
        interaction_error.abs().max(skipna=True)
    )
    require(
        maximum_interaction_error <= 1e-10,
        "variant-pair normalized-skew identity changed",
    )
    nonreference_active = frame[
        ["altref_active", "refalt_active", "altalt_active"]
    ].any(axis=1)
    any_state_active = frame[
        [
            "refref_active",
            "altref_active",
            "refalt_active",
            "altalt_active",
        ]
    ].any(axis=1)
    require(
        frame["any_active"].equals(nonreference_active),
        "variant-pair any_active no longer excludes the RR baseline",
    )
    require(
        frame["any_active_update"].equals(any_state_active),
        "variant-pair any_active_update no longer covers all four states",
    )
    rr_only_active_rows = int(
        (frame["refref_active"] & ~nonreference_active).sum()
    )
    require(
        set(frame["cell_type"].unique()) == set(CELL_TYPES),
        "pair cell partitions changed",
    )
    partitions = {}
    full_partitions = {}
    for cell in CELL_TYPES:
        selected = frame.loc[frame["cell_type"] == cell].reset_index(drop=True)
        slug = cell_slug(cell)
        public = selected_public(
            selected,
            PAIR_PUBLIC_COLUMNS,
            PAIR_PUBLIC_RENAME,
            ["design_id", "cell_type", "library"],
            "variant-pair",
        )
        path = (
            output_root
            / "Variant-Pairs"
            / f"variant-pairs-{slug}.parquet"
        )
        write_parquet(public, path)
        partitions[slug] = {
            "path": str(path.relative_to(output_root)),
            "rows": len(public),
            "unique_designs": int(selected["design_id"].nunique()),
            "variant_pair_groups": int(
                selected["variant_pair_group_id"].nunique()
            ),
            "variant_components": int(selected["component_id"].nunique()),
            "libraries": sorted(selected["library"].dropna().unique().tolist()),
            "bytes": path.stat().st_size,
            "sha256": sha256(path),
        }
        if full:
            full_path = (
                output_root
                / "Variant-Pairs"
                / f"variant-pairs-{slug}-full.parquet"
            )
            write_parquet(selected, full_path)
            full_partitions[slug] = {
                "path": str(full_path.relative_to(output_root)),
                "rows": len(selected),
                "unique_designs": int(selected["design_id"].nunique()),
                "variant_pair_groups": int(
                    selected["variant_pair_group_id"].nunique()
                ),
                "variant_components": int(
                    selected["component_id"].nunique()
                ),
                "libraries": sorted(
                    selected["library"].dropna().unique().tolist()
                ),
                "bytes": full_path.stat().st_size,
                "sha256": sha256(full_path),
            }
    result = {
        "description": (
            "Curated four-state variant-pair measurements joined to official "
            "Nature Supplementary Table 18 oligo sequences."
        ),
        "rows": len(frame),
        "workbook_designs": 8_904,
        "measured_designs": int(frame["design_id"].nunique()),
        "variant_grouping": variant_grouping,
        "sequence_geometry": {
            "valid_four_state_cycles": 8_904,
            "orientation_counts": orientation_counts,
        },
        "measurement_identity": {
            "formula": (
                "int_log2Skew = altalt_log2Skew - altref_log2Skew "
                "- refalt_log2Skew"
            ),
            "maximum_absolute_error": maximum_interaction_error,
            "any_active_definition": (
                "altref_active OR refalt_active OR altalt_active; "
                "RR baseline excluded"
            ),
            "any_active_update_definition": (
                "refref_active OR altref_active OR refalt_active "
                "OR altalt_active"
            ),
            "rr_only_active_rows": rr_only_active_rows,
        },
        "arrow_schemas": {
            "curated": schema_record(
                output_root
                / "Variant-Pairs"
                / "variant-pairs-a549.parquet"
            ),
        },
        "partitions": partitions,
    }
    if full:
        result["arrow_schemas"]["full"] = schema_record(
            output_root
            / "Variant-Pairs"
            / "variant-pairs-a549-full.parquet"
        )
        result["full_partitions"] = full_partitions
    return result


def normalize_saturation_id(values: pd.Series) -> pd.Series:
    return (
        values.astype("string")
        .str.replace("4763691", "4763491", regex=False)
        .str.replace("ALT", "Alt", regex=False)
        .str.replace(
            "6:41924998:C:G:A:wC",
            "6:41924998:C:G:A:wX",
            regex=False,
        )
        .str.replace(
            "6:41924998:C:G:R:wC",
            "6:41924998:C:G:R:wX",
            regex=False,
        )
    )


def load_saturation_sequences(path: Path) -> pd.DataFrame:
    sequences = pd.read_csv(path, sep="\t", dtype="string")
    require(
        list(sequences.columns)
        == ["sequence", "mut_pos", "mut_base", "final_id", "final_lsid"],
        "saturation sequence header changed",
    )
    sequences["final_id"] = normalize_saturation_id(sequences["final_id"])
    sequences["_mutation_code"] = sequences["final_id"].str.rsplit(
        ":", n=1
    ).str[-1]
    sequences["_background_id"] = sequences["final_id"].str.rsplit(
        ":", n=1
    ).str[0]
    baseline = sequences.loc[
        sequences["_mutation_code"].eq("m0"),
        ["_background_id", "sequence"],
    ].drop_duplicates()
    require(
        baseline["_background_id"].is_unique,
        "saturation backgrounds do not have one baseline sequence",
    )
    require(
        set(sequences["_background_id"]) == set(baseline["_background_id"]),
        "saturation background lacks an m0 baseline",
    )
    baseline_by_background = dict(
        baseline.itertuples(index=False, name=None)
    )
    mutation_pattern = re.compile(r"m([ACGT])([1-9][0-9]*)([ACGT])")
    for (
        sequence,
        position,
        mutation_base,
        mutation_code,
        background_id,
    ) in sequences[
        [
            "sequence",
            "mut_pos",
            "mut_base",
            "_mutation_code",
            "_background_id",
        ]
    ].drop_duplicates().itertuples(index=False, name=None):
        if mutation_code == "m0":
            require(
                pd.isna(position) and pd.isna(mutation_base),
                "saturation m0 source row carries mutation metadata",
            )
            continue
        match = mutation_pattern.fullmatch(str(mutation_code))
        require(match is not None, f"invalid saturation mutation code: {mutation_code}")
        reference, code_position, alternate = match.groups()
        code_position = int(code_position)
        require(
            int(position) == code_position
            and str(mutation_base).upper() == alternate
            and reference != alternate,
            f"saturation mutation code/position/base disagree: {mutation_code}",
        )
        baseline_sequence = baseline_by_background[background_id]
        require(
            len(baseline_sequence) == len(sequence),
            f"saturation sequence length disagrees with baseline: "
            f"{mutation_code}",
        )
        differences = [
            index
            for index, bases in enumerate(
                zip(baseline_sequence, sequence),
                start=1,
            )
            if bases[0] != bases[1]
        ]
        require(
            differences == [code_position]
            and baseline_sequence[code_position - 1] == reference
            and sequence[code_position - 1] == alternate,
            f"saturation sequence change disagrees with code: {mutation_code}",
        )
    grouped = sequences.groupby("final_id", dropna=False)["sequence"].nunique()
    require(
        int((grouped > 1).sum()) == 0,
        "one saturation ID maps to multiple sequences",
    )
    sequences = sequences[["final_id", "sequence"]].drop_duplicates()
    require(
        not sequences["final_id"].duplicated().any(),
        "duplicate saturation sequence IDs remain",
    )
    require(
        sequences["sequence"].str.fullmatch("[ACGT]+").all(),
        "invalid saturation sequence",
    )
    return sequences.rename(columns={"final_id": "ID"})


def process_saturation(
    output_root: Path,
    data_root: Path,
    full: bool = False,
) -> dict[str, Any]:
    source = data_root / "source/satmut.txt.gz"
    frame = pd.read_csv(source, sep="\t", low_memory=False)
    require(len(frame) == EXPECTED_ROWS["saturation"], "saturation row count changed")
    frame.insert(0, "source_index", range(len(frame)))
    sequences = load_saturation_sequences(
        data_root / "source/satmut_sequences.txt.gz"
    )
    frame = frame.merge(sequences, on="ID", how="left", validate="many_to_one")
    require(frame["sequence"].notna().all(), "unmatched saturation sequence")
    frame["sequence_length"] = frame["sequence"].str.len()
    observed_mutation_base = pd.Series(
        [
            sequence[int(position) - 1]
            if 1 <= int(position) <= len(sequence)
            else None
            for sequence, position in frame[
                ["sequence", "mut_pos"]
            ].itertuples(index=False, name=None)
        ],
        index=frame.index,
        dtype="string",
    )
    require(
        observed_mutation_base.notna().all(),
        "saturation mutation position is outside the assayed sequence",
    )
    nonbaseline = frame["oligomut"].ne("m0")
    mutation_matches = observed_mutation_base.eq(
        frame["mut_base"].astype("string").str.upper()
    )
    require(
        mutation_matches[nonbaseline].all(),
        "saturation mutation base does not match the assayed sequence",
    )
    frame["sequence_geometry_valid"] = (
        mutation_matches | ~nonbaseline
    )
    require(
        set(frame["indel"].dropna().unique()) <= {"yes"},
        "unexpected saturation indel value",
    )
    indel_rows = int(frame["indel"].eq("yes").sum())
    require(indel_rows == 9_472, "saturation indel row count changed")
    skew_error = (
        frame["log2Skew"]
        - frame["log2FC"]
        + frame["log2FC_baseline"]
    )
    maximum_skew_error = float(skew_error.abs().max(skipna=True))
    require(
        maximum_skew_error <= 1e-10,
        "saturation skew identity changed",
    )
    require(
        set(frame["cell_type"].unique()) == set(SATURATION_CELL_TYPES),
        "saturation cell partitions changed",
    )
    partitions = {}
    full_partitions = {}
    for cell in SATURATION_CELL_TYPES:
        selected = frame.loc[frame["cell_type"] == cell].reset_index(drop=True)
        slug = cell_slug(cell)
        public = selected_public(
            selected,
            SATURATION_PUBLIC_COLUMNS,
            SATURATION_PUBLIC_RENAME,
            ["ID", "cell_type"],
            "saturation",
        )
        public["is_indel"] = public["is_indel"].eq("yes")
        path = (
            output_root
            / "Saturation-Mutagenesis"
            / f"saturation-{slug}.parquet"
        )
        write_parquet(public, path)
        partitions[slug] = {
            "path": str(path.relative_to(output_root)),
            "rows": len(public),
            "unique_constructs": int(selected["ID"].nunique()),
            "parent_contexts": int(selected["sat_ref_parent"].nunique()),
            "bytes": path.stat().st_size,
            "sha256": sha256(path),
        }
        if full:
            full_path = (
                output_root
                / "Saturation-Mutagenesis"
                / f"saturation-{slug}-full.parquet"
            )
            write_parquet(selected, full_path)
            full_partitions[slug] = {
                "path": str(full_path.relative_to(output_root)),
                "rows": len(selected),
                "unique_constructs": int(selected["ID"].nunique()),
                "parent_contexts": int(
                    selected["sat_ref_parent"].nunique()
                ),
                "bytes": full_path.stat().st_size,
                "sha256": sha256(full_path),
            }
    result = {
        "description": (
            "Curated saturation-mutagenesis effects joined to exact assayed "
            "oligo sequences."
        ),
        "rows": len(frame),
        "unique_constructs": int(frame["ID"].nunique()),
        "parent_contexts": int(frame["sat_ref_parent"].nunique()),
        "sequence_geometry": {
            "nonbaseline_rows_checked": int(nonbaseline.sum()),
            "nonbaseline_rows_matching_mutation": int(
                mutation_matches[nonbaseline].sum()
            ),
            "baseline_rows": int((~nonbaseline).sum()),
            "baseline_rows_where_mut_base_is_metadata_not_sequence": int(
                (~mutation_matches & ~nonbaseline).sum()
            ),
            "indel_rows": indel_rows,
        },
        "measurement_identity": {
            "formula": "log2Skew = log2FC - log2FC_baseline",
            "maximum_absolute_error": maximum_skew_error,
        },
        "arrow_schemas": {
            "curated": schema_record(
                output_root
                / "Saturation-Mutagenesis"
                / "saturation-hepg2.parquet"
            ),
        },
        "partitions": partitions,
    }
    if full:
        result["arrow_schemas"]["full"] = schema_record(
            output_root
            / "Saturation-Mutagenesis"
            / "saturation-hepg2-full.parquet"
        )
        result["full_partitions"] = full_partitions
    return result


def build_all(
    output_root: Path = ROOT,
    data_root: Path = DATA_ROOT,
    full: bool = False,
    manifest: dict[str, Any] | None = None,
) -> dict[str, Any]:
    base_manifest = manifest or load_manifest()
    sources = base_manifest["sources"]
    inputs_before = validate_sources(data_root, base_manifest)
    adapters = adapter_metadata(
        data_root / "source/41586_2026_10121_MOESM5_ESM.xlsx"
    )
    datasets = {
        "mpra": process_mpra(output_root, data_root, full=full),
        "variant_pairs": process_variant_pairs(
            output_root, data_root, full=full
        ),
        "saturation": process_saturation(output_root, data_root, full=full),
    }
    require(
        inputs_before == validate_sources(data_root, base_manifest),
        "source changed during build",
    )
    manifest = {
        "manifest_version": 3,
        "sources": sources,
        "outputs": {
            "processing": processing_identity(),
            "oligo_design": adapters,
            "datasets": datasets,
            "hugging_face": {
                "recommended_repositories": {
                    "mpra": "siraj-mpra",
                    "variant_pairs": "siraj-variant-pairs",
                    "saturation": "siraj-saturation-mutagenesis",
                },
                "recommended_collection": "Siraj regulatory variant datasets",
                "splits": {
                    "mpra": [cell_slug(cell) for cell in CELL_TYPES],
                    "variant_pairs": [cell_slug(cell) for cell in CELL_TYPES],
                    "saturation": [
                        cell_slug(cell) for cell in SATURATION_CELL_TYPES
                    ],
                },
                "cell_types_are_splits_not_train_test": True,
            },
        },
        "contracts": ASSAY_CONTRACTS,
    }
    return manifest
