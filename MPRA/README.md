# Full single-variant MPRA

`process.py` joins the released `core_mpra.txt.gz` table to the official
Nature Supplementary Table 2 allele oligos, then writes one Parquet per cell
type:

```bash
python MPRA/process.py
```

The standard files retain all 2,720,352 association-context rows and select 31
useful columns. They add stable measurement grouping plus official allele
oligos. All 304,606 variant IDs in the processed table match one of the
365,762 official oligo designs.

The model-facing fields follow the shared release vocabulary: `pair_id`,
`sequence`, `alt_sequence`, `label`, and `cell_line`. The assay target remains
explicitly named `log2_skew`; association context remains assay-specific.

Use `python MPRA/process.py --full` to also write 119-column
`mpra-*-full.parquet` archival files. The curated and full files coexist.
`scripts/build_hf_release.py` copies only the standard curated files.

The sequence columns contain only the designed insert. They do not contain the
15 bp synthesis adapters. Four official variant designs contain `N` padding;
the published bases are preserved unchanged. The processor requires every
official allele-1 oligo to become its allele-2 oligo through exactly the
declared allele replacement. Detailed sequence QC columns remain available in
the full files.

See the top-level [`README.md`](../README.md#oligo-adapters) for the exact
adapter sequences.

| Output | Rows |
|---|---:|
| `mpra-a549.parquet` | 188,287 |
| `mpra-hct116.parquet` | 492,356 |
| `mpra-hepg2.parquet` | 680,458 |
| `mpra-k562.parquet` | 680,409 |
| `mpra-sknsh.parquet` | 678,842 |

See [`../DATASETS.md`](../DATASETS.md) for association-row and measurement-unit
definitions.

In particular, public `log2_skew` is the source `log2Skew`, a separately
fitted paired-model coefficient rather than
`alt_activity - ref_activity`.
