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

Each assay directory documents its experimental unit and schema.
Repository-wide invariants and exceptions are documented below.

## Repository layout

```text
MPRA/
|-- HF_DATASET_CARD.md
|-- process.py
`-- README.md
Variant-Pairs/
|-- HF_DATASET_CARD.md
|-- process.py
`-- README.md
Saturation-Mutagenesis/
|-- HF_DATASET_CARD.md
|-- process.py
`-- README.md
scripts/
|-- common.py
|-- download_data.py
|-- process.py
|-- refresh_manifest.py
|-- release.py
|-- siraj_processing.py
|-- verify_outputs.py
|-- build_hf_release.py
`-- run_all.sh
environment.yml
environment-lock-linux-64.txt
manifest.json
```

Each logical dataset owns its processor and documentation. Shared downloads,
whole-release orchestration, verification, and Hub packaging stay under
`scripts/`.

## Data conventions

- Preserve every released assay row, the ordered curated/full Arrow schemas,
  and source-native targets. Do not invent generic targets, genomic loci,
  train/validation/test assignments, or official metrics.
- Cell-line files are physical access partitions only. They are not
  train/validation/test splits.
- Exact stored sequences are: MPRA allele-1/allele-2 inserts from Nature
  Supplementary Table 2; variant-pair `RR`/`AR`/`RA`/`AA` inserts from
  Supplementary Table 18; and saturation constructs from
  `satmut_sequences.txt.gz`. They exclude 15 bp synthesis adapters and are
  never genome-re-extracted, padded, truncated, or forced to one length.
- Source-intended genomic coordinates are hg19/GRCh37. Upstream documentation
  supplies that assembly intent, but cohort-wide coordinates were not
  independently revalidated locally. MPRA source `variant_hg38`, published as
  `hg38_variant`, is source-provided lifted metadata rather than a local
  liftover. Sequence-geometry validation proves oligo consistency, not
  reference-genome placement.
- Recommended grouping is MPRA `pair_id` (or `variant` for variant holdout),
  variant-pair `component_id` for strict variant-disjoint evaluation (or
  `variant_pair_group_id` for pair-held-out evaluation), and saturation
  `parent_context_id` (or at least `background_id`). Variant-pair `pair_id`
  is only an exact center/window design identifier.
- Raw downloads, extracted inputs, and generated Parquets are gitignored.
  Normal download, processing, and verification read `HEAD:manifest.json`
  and require the working-tree copy to be byte-identical before use.
- Whole-release processing builds all requested Parquets in repository-local
  staging, compares them with the committed manifest, and only then replaces
  the release through a durable, recoverable transaction. Curated publication
  and full-artifact removal are one transaction. Publication and verification
  serialize on a repository-scoped OS file lock.
- Manifest refresh is a separate, explicit candidate-manifest workflow that
  does not modify the committed manifest or publish outputs. Hub releases use
  validated immutable generations and one atomic pointer replacement.
- Rights remain component-specific; see [NOTICE.md](NOTICE.md).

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
measurements, sequences, and biological context: 31 MPRA columns, 45
variant-pair columns, and 39 saturation columns. Comparable fields use the
same model-facing names where their meaning is genuinely shared:
`source_index`, `pair_id`, `sequence`, and `cell_line`. MPRA additionally has
`alt_sequence` and `label`; variant pairs also have `label`. Assay targets keep
their precise names: `log2_skew` or `interaction_log2_skew`.

`source_index` is the zero-based data-row index in the original processed
table. No `split` column is invented because the cell-type files are not
machine-learning train/test partitions.

The optional `*-full.parquet` files retain every processed column: 119 for
MPRA, 118 for variant pairs, and 43 for saturation mutagenesis.

| Assay family | Rows | Cell-type files |
|---|---:|---:|
| Full MPRA | 2,720,352 | 5 |
| Variant pairs | 33,820 | 5 |
| Saturation mutagenesis | 454,092 | 2 |

Sequences are source-native assay inserts, not fixed-length genome windows.
Current lengths are 73–200 bases for MPRA alleles, 181–200 for variant-pair
states, and 189–200 for saturation constructs. Indel designs are preserved;
9,472 saturation rows have `is_indel == True`.

For machine-learning evaluation, group repeated biology rather than treating
the cell-line files as ready-made splits: MPRA by `pair_id` (or `variant`),
variant pairs by `component_id` for strict variant-disjoint evaluation (or
`variant_pair_group_id` for pair-held-out evaluation), and saturation
mutation families by `parent_context_id`.

## Environment

```bash
bash scripts/create_environment.sh
# Exact audited Linux packages:
bash scripts/create_environment.sh --locked
mamba activate siraj-processing
```

The default command solves `environment.yml`; `--locked` uses
`environment-lock-linux-64.txt` and requires Linux x86-64. An optional
environment name can be positional or passed with `--name`. There is no
`requirements-lock.txt` because the environment has no pip-managed
dependencies. Environment creation and every processing/verification entry
point validate the platform and exact installed Conda package builds and
hashes against the committed explicit lock.

## Build

Fresh standalone full build:

```bash
bash scripts/run_all.sh --full
```

That one command downloads every required official input, extracts the four
source tables, writes the twelve curated Parquets and twelve full archival
siblings, and verifies the complete output set. It invokes Python through
the named `siraj-processing` Mamba environment rather than the caller's
ambient interpreter.

For a custom environment created with `scripts/create_environment.sh NAME`:

```bash
SIRAJ_PROCESSING_ENVIRONMENT=NAME bash scripts/run_all.sh --full
```

Explicitly omit the full archival siblings when storage is constrained:

```bash
bash scripts/run_all.sh --curated-only
```

Reuse the already downloaded official files:

```bash
mamba run --name siraj-processing python scripts/download_data.py \
  --reuse-preprocess /path/to/data_preprocess.zip \
  --reuse-satmut /path/to/data_satmut.zip \
  --reuse-mpra-supplement /path/to/41586_2026_10121_MOESM4_ESM.xlsx \
  --reuse-methods-supplement /path/to/41586_2026_10121_MOESM5_ESM.xlsx \
  --reuse-supplement /path/to/41586_2026_10121_MOESM9_ESM.xlsx
mamba run --name siraj-processing python scripts/process.py --full
mamba run --name siraj-processing python scripts/verify_outputs.py
```

Normal processing stages the release and requires its generated declarations
and hashes to match the byte-identical committed golden manifest before
replacing any output. It cannot bless changed data. To prepare an intentional
refresh without publishing or modifying `manifest.json`, generate an explicit
candidate:

```bash
mamba run --name siraj-processing python scripts/refresh_manifest.py \
  --candidate-manifest /review/path/siraj-manifest-candidate.json
```

After review, stage/publish and verify only through the explicit refresh mode:

```bash
mamba run --name siraj-processing python scripts/process.py --full \
  --candidate-manifest /review/path/siraj-manifest-candidate.json
mamba run --name siraj-processing python scripts/verify_outputs.py --full \
  --candidate-manifest /review/path/siraj-manifest-candidate.json
```

Candidate processing and verification require exactly one explicit mode:
`--full` or `--curated-only`. This prevents a reviewed candidate from being
used across mixed curated/full generations. `scripts/run_all.sh` snapshots a
candidate once into an exclusive read-only repository-local file, records its
SHA-256, and passes that same snapshot and expected digest to download,
processing, and verification. Mutation or replacement of the snapshot is
rejected, and the snapshot is retained until the complete workflow exits.

The reviewed candidate must then replace `manifest.json` in the same commit as
the processing change. Until that commit exists, normal commands intentionally
continue to reject the dirty manifest/code identity.

No-op full verification of already generated curated and full outputs (no
download or processing step):

```bash
mamba run --name siraj-processing python scripts/verify_outputs.py
```

The full build downloads about 1.13 GB and processes a 2.31 GB uncompressed
MPRA table. Downloads use three bounded attempts, a 300-second timeout per
attempt, exact byte/SHA-256 validation, and atomic replacement.

Raw/generated data are gitignored. `manifest.json` is used by the scripts to
validate source and output files.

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
as access splits within each repository, not train/test assignments.

The standard assay files are the exact trimmed model-ready views copied by the
Hub builder:

- MPRA: all 2,720,352 association-context rows and 31 selected/derived columns,
  including a stable pair ID, context count, and representative flag;
- variant pairs: all rows and 45 selected measurement, sequence, and grouping
  columns; and
- saturation mutagenesis: all rows and 39 primary measurement/sequence
  columns.

Optional `*-full.parquet` files are written alongside those standard files and
retain all processed columns. They are never copied to the Hub release.

```bash
mamba run --name siraj-processing python scripts/build_hf_release.py \
  --output /path/to/hf-datasets/siraj
```

The requested output path becomes a managed symlink to an immutable generation
containing `siraj-mpra/`, `siraj-variant-pairs/`, and
`siraj-saturation-mutagenesis/`. Every source file descriptor and staged file
is checked directly against manifest bytes, SHA-256, row count, and Arrow
schema. One atomic pointer replacement publishes all three releases; the prior
generation remains available for rollback through final validation. Existing
unmanaged output directories are rejected rather than migrated non-atomically.
The builder requires a clean Git HEAD, but cards retain stable `main` branch
processing and documentation links rather than commit-specific URLs. Exact
processing revisions remain internal manifest/provenance data. Card bytes are
loaded from the captured clean HEAD Git blobs, and concurrent publishers
serialize on an output-root-scoped OS file lock through pointer validation and
generation cleanup. While holding that lock, startup and final cleanup remove
exact stale managed `.pointer-<uuid>` symlinks left by interruption. A valid
managed `.rollback-<uuid>` symlink is durable recovery state: startup
atomically restores the public pointer to its contained generation before
removing the rejected generation. Malformed, symlinked-generation, and
outside-root sidecars are rejected without changing the public pointer or
external target. Before every public pointer replacement, the builder
exclusively writes and fsyncs a journal containing the staged generation and
the previous direct generation pointer (or explicit no-previous state). The
journal is cleared only after staged-release validation succeeds; startup
rolls back any journaled unvalidated pointer before generation cleanup.

## Verification

```bash
mamba run --name siraj-processing python scripts/verify_outputs.py
mamba run --name siraj-processing python scripts/test_locking.py -v
mamba run --name siraj-processing python scripts/test_candidate_modes.py -v
```

The default verifier checks every curated and declared full Parquet
against tracked hashes, byte sizes, row counts, and ordered Arrow schemas. It
also rejects undeclared files in the output directories and checks concrete
partition, sequence, grouping, measurement, and evaluation-status properties
against manifest declarations. Use `--curated-only` only as an explicit
opt-out from reading the full files.

```bash
mamba run --name siraj-processing python scripts/verify_outputs.py \
  --reconstruct
```

`--reconstruct` additionally rebuilds in repository-local staging and compares
exact outputs. This is deterministic same-implementation reconstruction, not
verification by an independent oracle.

It also enforces the published measurement definitions:

- full-MPRA `log2Skew` is a separate paired-model coefficient and must not
  collapse to `B_log2FC - A_log2FC`;
- pair `int_log2Skew` must equal the contrast of the three normalized
  `*_log2Skew` values; and
- saturation `log2Skew` must equal `log2FC - log2FC_baseline`.

Curated variant-pair `any_active` is the OR of `AR`, `RA`, and `AA` and
intentionally excludes the `RR` baseline; the full-only source field
`any_active_update` includes all four states.

The latter two transformations are exactly reproducible from released
processed columns. The upstream full-MPRA paired fit is not independently
recreated from a separate raw-read oracle because the released paper pipeline
starts from fitted RDS/result objects rather than a complete raw
barcode-to-model workflow.

The MPRA significance field contains 412 source-native positive infinities in
`log2_skew_log_padj`. They are preserved without clipping. Consumers that
cannot ingest infinities should mask the feature and retain an infinity
indicator.

## Coordinate limitations

The source intends genomic coordinates as hg19/GRCh37, as documented
upstream. This repository preserves that assembly meaning but did not
independently revalidate cohort-wide coordinates locally. The MPRA source
field `variant_hg38`, published as `hg38_variant`, is source-provided lifted
metadata and is not locally re-derived. Saturation `pos` is an hg19/GRCh37
genomic position, whereas `mutation_position` is a one-based position inside
the assayed oligo. On `m0`, it is focal-variant metadata rather than an
applied edit. Sequence-geometry checks validate assay constructs, not genomic
placement or liftover.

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

Processing code is MIT licensed. Zenodo data are CC BY-NC 4.0, official Nature
supplements are CC BY 4.0, and the consulted upstream analysis code is
GPL-3.0. Generated outputs retain the applicable component terms; see the
non-flattened rights matrix in [NOTICE.md](NOTICE.md).
