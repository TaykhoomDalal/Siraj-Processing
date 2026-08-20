# Variant-pair MPRA

`process.py` joins the released `haplos_master_table.txt.gz` measurements to
the exact `RR`, `AR`, `RA`, and `AA` oligos in official Nature Supplementary
Table 18:

```bash
python Variant-Pairs/process.py
```

With `--full`, it preserves all 103 released measurement columns and adds:

- `source_index`;
- stable `design_id`;
- `sequence_orientation` and `sequence_geometry_valid`;
- `rr_sequence`, `ar_sequence`, `ra_sequence`, and `aa_sequence`; and
- each sequence length.

The workbook contains 8,904 complete designed cycles. The processed
measurement table has 33,820 rows covering 8,144 design keys.
All four required transitions (`RR→AR`, `RR→RA`, `AR→AA`, and `RA→AA`) are
validated against the declared alleles in one consistent orientation.

The standard files contain 42 primary measurement, sequence, effect, and
activity-call columns. Public `sequence` is the `RR` baseline,
`interaction_log2_skew` is the published interaction, and `label` is the
published interaction call. Use `python Variant-Pairs/process.py --full` to
additionally write 115-column `variant-pairs-*-full.parquet` files.
`scripts/build_hf_release.py` copies only the standard curated files.

See [`../DATASETS.md`](../DATASETS.md) for the four-state measurement and the
important distinction between raw `*_Log2FC` and normalized `*_log2Skew`.
The stored oligos exclude synthesis adapters; see the top-level
[`README.md`](../README.md#oligo-adapters).
