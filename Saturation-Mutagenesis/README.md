# Saturation mutagenesis

`process.py` joins `satmut.txt.gz` to exact oligo sequences from
`satmut_sequences.txt.gz`:

```bash
python Saturation-Mutagenesis/process.py
```

It writes one Parquet for HepG2 and one for K562. Both contain the same 227,046
construct IDs across 159 parent contexts, for 454,092 total measurements.

With `--full`, all 39 released measurement columns are retained and the
processor adds `source_index`, `sequence`, `sequence_length`, and
`sequence_geometry_valid`.
Every non-baseline mutant is required to carry `mut_base` at the one-based
`mut_pos`.

For `oligomut == "m0"`, no saturation edit was applied. The published
`mut_pos` and `mut_base` fields were reset to focal-variant metadata and need
not match the background sequence; those baseline rows are valid by
definition.

The standard files contain 39 primary design, sequence, activity, effect, and
emVar columns. Public `log2_skew` is the source `log2Skew`. Use
`python Saturation-Mutagenesis/process.py --full` to
additionally write 43-column `saturation-*-full.parquet` files.
`scripts/build_hf_release.py` copies only the standard curated files.

See [`../DATASETS.md`](../DATASETS.md) for the difference between absolute
activity, parent-relative skew, and empirical-Bayes effects.
The stored sequences exclude synthesis adapters; see the top-level
[`README.md`](../README.md#oligo-adapters).
