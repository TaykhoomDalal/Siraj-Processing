# Variant-pair MPRA

`process.py` joins the released `haplos_master_table.txt.gz` measurements to
the exact `RR`, `AR`, `RA`, and `AA` oligos in official Nature Supplementary
Table 18:

```bash
python Variant-Pairs/process.py \
  --output /path/to/empty/variant-pair-staging
```

This is a nonpublishing staging command: it requires a new output directory,
reconstructs the assay, and validates every staged file against the selected
manifest. Whole-release publication is only performed by `scripts/process.py`.

With `--full`, it preserves all 103 released measurement columns and adds:

- `source_index`;
- stable `design_id`;
- canonical ordered `ordered_variant_pair_id` and unordered
  `variant_pair_group_id`;
- shared-variant graph `component_id`;
- `sequence_orientation` and `sequence_geometry_valid`;
- `rr_sequence`, `ar_sequence`, `ra_sequence`, and `aa_sequence`; and
- each sequence length.

The workbook contains 8,904 complete designed cycles. The processed
measurement table has 33,820 rows covering 8,144 design keys.
All four required transitions (`RR→AR`, `RR→RA`, `AR→AA`, and `RA→AA`) are
validated against the declared alleles in one consistent orientation.
State sequences span 181–200 bases; 994 measured designs have unequal state
lengths because indel alleles are preserved.

The standard files contain 45 primary measurement, sequence, effect, grouping,
and activity-call columns. Public `sequence` is the `RR` baseline,
`interaction_log2_skew` is the published interaction, and `label` is the
published interaction call. Pass `--full` to the staging command to
additionally write 118-column `variant-pairs-*-full.parquet` files.
`scripts/build_hf_release.py` copies only the standard curated files.

The normalized interaction is
`altalt_log2_skew - altref_log2_skew - refalt_log2_skew`; it is not the
corresponding contrast of raw `*_activity` values.
The stored oligos exclude synthesis adapters; see the top-level
[`README.md`](../README.md#oligo-adapters).

Curated `any_active` is the OR of the `AR`, `RA`, and `AA` activity calls and
intentionally excludes `RR`. The full-only `any_active_update` source field
includes all four states.

`pair_id` represents `(variant1, variant2, center_variant, window)` and must
not be treated as biological pair identity. `ordered_variant_pair_id`
canonicalizes `(variant1, variant2)`, while `variant_pair_group_id`
canonicalizes the unordered pair across centers, windows, cell lines, and
libraries. For strict variant-disjoint train/test evaluation, group by
`component_id`, the connected component of the graph whose vertices are
variants and whose edges are unordered assayed pairs. This keeps every reused
variant together. The 2,522 biological pair groups form 1,832 components over
4,080 variants; the maximum component sizes are 10 variants and 19 pair edges.
The 42 repeated exact four-state sequence cycles are confined to their
biological pair groups. Cell-line files remain access partitions, not
train/test splits.

The source intends variant coordinates as hg19/GRCh37, as documented
upstream. They and the released `distance` support source oligo design joins,
but cohort-wide coordinates were not independently revalidated locally.
