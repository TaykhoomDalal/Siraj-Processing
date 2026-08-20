# Siraj processing

This repository converts the three main processed assay families from Siraj et
al. into reproducible, cell-type-partitioned Parquet files:

1. the full single-variant massively parallel reporter assay (MPRA);
2. the four-state nearby variant-pair MPRA; and
3. saturation mutagenesis around selected regulatory variants.

No source data are committed. The downloader uses the official Zenodo release
and official Nature Supplementary Tables 2, 18, and 31, verifies exact byte
sizes and SHA-256 hashes, and extracts only the four Zenodo source tables
needed for these outputs.

See [DATASETS.md](DATASETS.md) for what each assay measures, why it is useful,
and the proposed Hugging Face organization.

## Repository layout

```text
MPRA/
|-- process.py
`-- README.md
Variant-Pairs/
|-- process.py
`-- README.md
Saturation-Mutagenesis/
|-- process.py
`-- README.md
scripts/
|-- download_data.py
|-- process.py
|-- verify_outputs.py
|-- build_hf_release.py
`-- run_all.sh
```

Each logical dataset owns its processor and documentation. Shared downloads,
whole-release orchestration, verification, and Hub packaging stay under
`scripts/`.

## Outputs

The standard filenames are curated, Hugging Face-ready tables. Passing
`--full` also writes an archival sibling beside each one:
`mpra-a549-full.parquet`, `variant-pairs-a549-full.parquet`, and so on.

```text
MPRA/
|-- mpra-a549.parquet
|-- mpra-hct116.parquet
|-- mpra-hepg2.parquet
|-- mpra-k562.parquet
`-- mpra-sknsh.parquet

Variant-Pairs/
|-- variant-pairs-a549.parquet
|-- variant-pairs-hct116.parquet
|-- variant-pairs-hepg2.parquet
|-- variant-pairs-k562.parquet
`-- variant-pairs-sknsh.parquet

Saturation-Mutagenesis/
|-- saturation-hepg2.parquet
`-- saturation-k562.parquet
```

Every standard table retains all rows while selecting the primary identifiers,
measurements, sequences, and biological context: 31 MPRA columns, 42
variant-pair columns, and 39 saturation columns. Comparable fields use the
same model-facing names where their meaning is genuinely shared:
`source_index`, `pair_id`, `sequence`, and `cell_line`. MPRA additionally has
`alt_sequence` and `label`; variant pairs also have `label`. Assay targets keep
their precise names: `log2_skew` or `interaction_log2_skew`.

`source_index` is the zero-based data-row index in the original processed
table. No `split` column is invented because the cell-type files are not
machine-learning train/test partitions.

The optional `*-full.parquet` files retain every processed column: 119 for
MPRA, 115 for variant pairs, and 43 for saturation mutagenesis.

| Assay family | Rows | Cell-type files |
|---|---:|---:|
| Full MPRA | 2,720,352 | 5 |
| Variant pairs | 33,820 | 5 |
| Saturation mutagenesis | 454,092 | 2 |

## Environment

```bash
bash scripts/create_environment.sh
mamba activate siraj-processing
```

## Build

Fresh standalone build:

```bash
bash scripts/run_all.sh
```

That one command downloads every required official input, extracts the four
source tables, writes the twelve curated Parquets, and independently rebuilds
them for verification.

Add every released column without replacing the curated files:

```bash
bash scripts/run_all.sh --full
```

Reuse the already downloaded official files:

```bash
python scripts/download_data.py \
  --reuse-preprocess /path/to/data_preprocess.zip \
  --reuse-satmut /path/to/data_satmut.zip \
  --reuse-mpra-supplement /path/to/41586_2026_10121_MOESM4_ESM.xlsx \
  --reuse-methods-supplement /path/to/41586_2026_10121_MOESM5_ESM.xlsx \
  --reuse-supplement /path/to/41586_2026_10121_MOESM9_ESM.xlsx
python scripts/process.py --full
python scripts/verify_outputs.py --full
```

The full build downloads about 1.13 GB and processes a 2.31 GB uncompressed
MPRA table. Generated data are gitignored.

## Oligo adapters

The stored Parquet sequence columns are the designed assay inserts. They do
**not** include synthesis adapters, so normal model input should use them
unchanged.

The methods state that synthesis placed a 15 bp adapter on each side of the
designed insert. Official Supplementary Table 31 primers give:

```text
5' adapter: ACTGGCCGCTTGACG
3' adapter: CACTGCGGCTCCTGC
```

A full synthesized sequence is therefore:

```text
ACTGGCCGCTTGACG + stored_sequence + CACTGCGGCTCCTGC
```

If a user starts from a full synthesis sequence instead of these Parquet
columns, the designed insert is `sequence[15:-15]`.

## Hugging Face releases

The builder creates three Hub-ready repositories, one per assay schema:

- `siraj-mpra`;
- `siraj-variant-pairs`; and
- `siraj-saturation-mutagenesis`.

They can be grouped in one Hugging Face Collection. Cell types are represented
as splits within each repository.

The standard assay files are the exact trimmed model-ready views copied by the
Hub builder:

- MPRA: all 2,720,352 association-context rows and 31 selected/derived columns,
  including a stable pair ID, context count, and representative flag;
- variant pairs: all rows and 42 primary measurement/sequence columns; and
- saturation mutagenesis: all rows and 39 primary measurement/sequence
  columns.

Optional `*-full.parquet` files are written alongside those standard files and
retain all processed columns. They are never copied to the Hub release.

```bash
python scripts/build_hf_release.py --output /path/to/hf-datasets/siraj
```

This writes `siraj-mpra/`, `siraj-variant-pairs/`, and
`siraj-saturation-mutagenesis/` under the requested output directory, each
with its own dataset card and flat Parquet files.

## Verification

```bash
python scripts/verify_outputs.py
```

The verifier rebuilds all twelve curated Parquet files from the pinned sources
in a temporary directory and requires exact manifests and file hashes. After a
full build, `python scripts/verify_outputs.py --full` also reconstructs and
compares every full-column sibling.

It also enforces the published measurement definitions:

- full-MPRA `log2Skew` is a separate paired-model coefficient and must not
  collapse to `B_log2FC - A_log2FC`;
- pair `int_log2Skew` must equal the contrast of the three normalized
  `*_log2Skew` values; and
- saturation `log2Skew` must equal `log2FC - log2FC_baseline`.

The latter two transformations are exactly reproducible from released
processed columns. The upstream full-MPRA paired fit is not independently
recreated from raw sequencing reads because the released paper pipeline starts
from fitted RDS/result objects rather than a complete raw barcode-to-model
workflow.

## Sources

- Nature article:
  <https://doi.org/10.1038/s41586-026-10121-6>
- Zenodo release:
  <https://zenodo.org/records/15297965>
- Official Supplementary Table 18:
  <https://static-content.springer.com/esm/art%3A10.1038%2Fs41586-026-10121-6/MediaObjects/41586_2026_10121_MOESM9_ESM.xlsx>
- Official Supplementary Table 2:
  <https://static-content.springer.com/esm/art%3A10.1038%2Fs41586-026-10121-6/MediaObjects/41586_2026_10121_MOESM4_ESM.xlsx>
- Official Supplementary Table 31:
  <https://static-content.springer.com/esm/art%3A10.1038%2Fs41586-026-10121-6/MediaObjects/41586_2026_10121_MOESM5_ESM.xlsx>

## License

Processing code is MIT licensed. Source and generated data retain their
original terms; see [NOTICE.md](NOTICE.md).
