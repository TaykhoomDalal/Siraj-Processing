# Saturation mutagenesis

`process.py` joins `satmut.txt.gz` to exact oligo sequences from
`satmut_sequences.txt.gz`:

```bash
python Saturation-Mutagenesis/process.py \
  --output /path/to/empty/saturation-staging
```

This is a nonpublishing staging command: it requires a new output directory,
reconstructs the assay, and validates every staged file against the selected
manifest. Whole-release publication is only performed by `scripts/process.py`.

It writes one Parquet for HepG2 and one for K562. Both contain the same 227,046
construct IDs across 159 parent contexts, for 454,092 total measurements.

With `--full`, all 39 released measurement columns are retained and the
processor adds `source_index`, `sequence`, `sequence_length`, and
`sequence_geometry_valid`.
Every non-baseline mutant must differ from its `m0` background at exactly one
base. The independently parsed `oligomut` code, one-based `mut_pos`,
`mut_base`, background base, and changed sequence base must all agree.

For `oligomut == "m0"`, no saturation edit was applied. The published
`mut_pos` and `mut_base` fields were reset to focal-variant metadata and need
not match the background sequence; those baseline rows are valid by
definition.

Source `pos` is intended as an hg19/GRCh37 genomic position and is not the
oligo index. Upstream documents that assembly intent, but cohort-wide
coordinates were not independently revalidated locally. Public
`mutation_position` is the released one-based position inside `sequence` for
applied edits.

The standard files contain 39 primary design, sequence, activity, effect, and
emVar columns. Public `log2_skew` is the source `log2Skew`. Pass `--full` to
the staging command to additionally write 43-column
`saturation-*-full.parquet` files.
`scripts/build_hf_release.py` copies only the standard curated files.

Public `log2_skew` is parent-relative and equals
`activity - baseline_activity`; `posterior_log2_skew` is the separate
empirical-Bayes shrunken effect.
The stored sequences exclude synthesis adapters; see the top-level
[`README.md`](../README.md#oligo-adapters).

Construct sequences have lengths 189, 192, 197, 199, or 200 bases. All 9,472
rows marked as indels are retained. Group held-out evaluations by
`parent_context_id` (or at least `background_id`) so related mutations do not
cross partitions; cell-line files are access partitions only.
