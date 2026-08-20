---
license: cc-by-nc-4.0
configs:
  - config_name: default
    data_files:
      - split: a549
        path: variant-pairs-a549.parquet
      - split: hct116
        path: variant-pairs-hct116.parquet
      - split: hepg2
        path: variant-pairs-hepg2.parquet
      - split: k562
        path: variant-pairs-k562.parquet
      - split: sknsh
        path: variant-pairs-sknsh.parquet
---

# Siraj variant-pair MPRA

Four-state measurements for nearby variant pairs from Siraj et al., joined to
the official Nature Supplementary Table 18 `RR`, `AR`, `RA`, and `AA` oligo
sequences. The release contains 33,820 measured rows covering 8,144 designed
variant-pair windows in at least one cell type.

The table supports additivity, regulatory epistasis, haplotype, and model
edit-response analyses. Public `interaction_log2_skew` is the source
`int_log2Skew`; it belongs to the normalized state-effect layer, not the raw
activity contrast.

The released normalized values satisfy
`interaction_log2_skew = altalt_log2_skew - altref_log2_skew -
refalt_log2_skew`.

Cell-type names are convenient data splits, not machine-learning train/test
partitions.

## Oligo sequence convention

`sequence`, `altref_sequence`, `refalt_sequence`, and `altalt_sequence`
contain the designed assay inserts for the four states, with no synthesis
adapters. A full synthesized oligo was:

```text
ACTGGCCGCTTGACG + stored_sequence + CACTGCGGCTCCTGC
```

If starting from a full synthesis sequence, trim `sequence[15:-15]`.
`sequence_geometry_valid` confirms the complete four-transition cycle, and
`sequence_orientation` records direct or reverse-complement orientation.

## State names

| State | Variant 1 | Variant 2 |
|---|---|---|
| `refref` / `RR` | reference | reference |
| `altref` / `AR` | alternate | reference |
| `refalt` / `RA` | reference | alternate |
| `altalt` / `AA` | alternate | alternate |

## Columns

The public table contains 42 selected columns. The complete 115-column source
table remains reproducible with `--full` in the linked processing repository.

| Columns | Meaning |
|---|---|
| `source_index` | Zero-based data-row index in `haplos_master_table.txt.gz`. |
| `pair_id` | Stable hash-derived identifier for the variant pair, center, and window. |
| `sequence`, `altref_sequence`, `refalt_sequence`, `altalt_sequence` | Exact official Supplementary Table 18 `RR`, `AR`, `RA`, and `AA` oligos. |
| `label` | Published interaction `emVar` call. |
| `interaction_log2_skew`, `interaction_log2_skew_se`, `interaction_log2_skew_padj` | Published normalized double-edit interaction, standard error, and adjusted significance score. |
| `cell_line`, `library` | Assayed cell line and oligo-library batch. |
| `variant1`, `variant2` | `chrom:position:reference:alternate` identifiers for the two variants. |
| `center_variant` | Which variant was used to center the oligo. |
| `window` | `left`, `middle`, or `right` placement of the pair in the oligo. |
| `distance` | Genomic distance between the two variants in bases. |
| `{state}_activity`, `{state}_activity_se` | Absolute reporter activity and standard error for all four states. |
| `altref_log2_skew`, `refalt_log2_skew`, `altalt_log2_skew` | Each non-reference state relative to `refref` in the paired normalized model. |
| `altref_log2_skew_se`, `refalt_log2_skew_se`, `altalt_log2_skew_se` | Standard errors for those normalized state effects. |
| `{state}_is_active` | Published activity calls for all four states. |
| `altref_label`, `refalt_label`, `altalt_label` | Published expression-modulating-variant calls for the three non-reference states. |
| `any_active`, `any_emvar` | Whether any state is active or any non-reference state is an emVar. |
| `sequence_orientation` | Orientation in which all four declared allele transitions validate; all released designs are direct. |
| `sequence_geometry_valid` | `True` only when all four required state transitions match the declared alleles. |

The complete `--full` output additionally retains raw count summaries,
sequence lengths, regulatory annotations, and every other processed source
column. It is not uploaded to this Hub repository.

## Processing and verification

The complete downloader, Supplementary Table 18 join, four-state geometry
checks, source hashes, and independent reconstruction verifier are available
at:

<https://github.com/TaykhoomDalal/Siraj-Processing/tree/main/Variant-Pairs>

## Citation

Siraj, L. et al. *Functional dissection of complex trait variants at
single-nucleotide resolution*. Nature (2026).
<https://doi.org/10.1038/s41586-026-10121-6>

## License

The Zenodo measurements are CC BY-NC 4.0 and the official Nature supplement is
CC BY 4.0. The combined dataset uses CC BY-NC 4.0.
