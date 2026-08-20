# What the Siraj datasets contain

The paper measures regulatory activity at three complementary scales. These
tables should not be collapsed into one schema: they have different
experimental units and answer different biological questions.

## 1. Full single-variant MPRA

**Sources:** `core_mpra.txt.gz` plus official Nature Supplementary Table 2.

**Row unit:** one variant, cell type, oligo library, result ID, and
fine-mapping or control context.

**Measurement unit:** `(variant, cell_type, library, ID)`.

The paper assayed 221,412 fine-mapped trait-associated variants in five cell
types. The released processed table is larger because it also contains
controls and repeats an assay measurement when a variant belongs to multiple
trait, tissue, gene, or credible-set records.

The Parquet release contains 2,720,352 rows and 304,606 distinct released
variant IDs:

| Cell type | Rows |
|---|---:|
| A549 | 188,287 |
| HCT116 | 492,356 |
| HepG2 | 680,458 |
| K562 | 680,409 |
| SK-N-SH | 678,842 |

The complete processed table combines:

- variant and allele identity;
- exact allele-1 and allele-2 assayed oligo sequences;
- UK Biobank, Biobank Japan, GTEx, or control provenance;
- fine-mapping statistics such as posterior inclusion probability;
- reference- and alternate-allele reporter activity;
- `log2Skew`, the alternate-versus-reference allelic effect;
- activity and expression-modulating-variant (`emVar`) calls;
- cell type and oligo library;
- coding, promoter, conservation, chromatin, and footprint annotations.

The trimmed public view keeps the sequences, primary effects, uncertainty,
published calls, measurement grouping, and association context. Broad external
annotation families remain in the `--full` files so they cannot be mistaken
for sequence-model inputs.

The processor verifies that every official allele-1 oligo becomes its allele-2
oligo through exactly the declared allele replacement.

**Why it is interesting:** this is the broad map for asking which fine-mapped
human variants directly alter regulatory activity, in which cell types, and
whether sequence models add signal beyond genetic and regulatory annotations.

**Important caveat:** rows are association records, not unique assay
measurements. The curated files preserve every context and add:

- `pair_id`, a stable identifier for the measurement unit;
- `measurement_context_count`, the number of rows carrying that measurement;
  and
- `is_measurement_representative`, which marks the first source row for each
  measurement.

Filter `is_measurement_representative` for one row per assay measurement.
Keep all rows when cohort, trait, tissue, gene, region, or credible-set context
matters.

The public `log2_skew` field is the source `log2Skew`: the published
coefficient from the paired allele model. It is
not calculated by subtracting the two separately fitted activity columns:
every released row differs from `alt_activity - ref_activity`. Reproducing that
coefficient from sequencing reads would require the complete upstream
MPRAsuite barcode map, normalization state, design matrix, filters, and fitted
model configuration. The public paper code starts from fitted RDS/result files
rather than rebuilding that model from raw reads.

## 2. Variant-pair MPRA

**Sources:** `haplos_master_table.txt.gz` plus official Nature Supplementary
Table 18.

**Experimental unit:** a nearby variant pair measured in four allelic states:

| State | Variant 1 | Variant 2 |
|---|---|---|
| `RR` | reference | reference |
| `AR` | alternate | reference |
| `RA` | reference | alternate |
| `AA` | alternate | alternate |

Each output row is one measured design window, library, and cell type. The
processor adds the exact released `RR`, `AR`, `RA`, and `AA` oligo sequences
from Supplementary Table 18.

Every designed cycle is checked in all four directions: `RR→AR` and `RA→AA`
must apply variant 1, while `RR→RA` and `AR→AA` must apply variant 2 in one
consistent direct or reverse-complement orientation.

Supplementary Table 18 contains 8,904 complete designed state cycles. The
processed measurement table contains 33,820 rows covering 8,144 of those
design keys in at least one cell type.

The table contains:

- absolute activity (`*_Log2FC`) and standard errors for all four states;
- reference-normalized single and double effects (`*_log2Skew`);
- the published interaction `int_log2Skew` and its standard error;
- activity, emVar, interaction, meta-analysis, and fine-mapping annotations;
- window placement, centered variant, distance, library, and cell type.

**Why it is interesting:** singles and doubles are measured in the same assay,
so the data can test additivity, local regulatory epistasis, haplotype effects,
and whether a model's edit-response operator predicts measured double-edit
behavior.

**Critical scale distinction:** `int_log2Skew` is formed from the normalized
`*_log2Skew` layer. It is not generally equal to
`altalt_Log2FC - altref_Log2FC - refalt_Log2FC + refref_Log2FC`. Do not attach
`int_log2SkewSE` to that raw-activity contrast.

The public `interaction_log2_skew` field is the source `int_log2Skew`. The
released normalized values satisfy exactly:

```text
int_log2Skew =
    altalt_log2Skew - altref_log2Skew - refalt_log2Skew
```

## 3. Saturation mutagenesis

**Sources:** `satmut.txt.gz` plus `satmut_sequences.txt.gz`.

**Experimental unit:** one nucleotide edit within a selected regulatory
element or variant-pair background, measured in HepG2 or K562.

The processor joins each result to its exact assayed sequence. The table
contains:

- parent element and focal variant identities;
- mutated position and base;
- whether the background contains a variant pair;
- absolute activity and uncertainty;
- activity relative to the unmutated parent (`log2Skew`);
- empirical-Bayes shrunken effects;
- emVar and focal-variant annotations.

Every non-baseline mutation is checked at its one-based `mut_pos`. On `m0`
baseline rows, `mut_pos` and `mut_base` are focal-variant metadata rather than
an applied saturation edit and are not required to match the background.

**Why it is interesting:** this is a base-resolution perturbation map around
functional variants. It can reveal motif grammar, identify compensatory or
context-dependent bases, and test whether sequence models localize the same
regulatory dependencies.

The release contains 454,092 rows: the same 227,046 unique assayed constructs
in HepG2 and K562, spanning 159 released parent contexts.

The public `log2_skew` field is the source `log2Skew`, which is
algebraically reproducible:

```text
log2Skew = log2FC - log2FC_baseline
```

## Shared public vocabulary

The three trimmed views share names only when the semantics match:

| Column | Meaning |
|---|---|
| `source_index` | Zero-based row index in the original processed table. |
| `pair_id` | Stable assay example or matched-sequence identifier. |
| `sequence` | Primary assayed sequence; reference or baseline where a contrast exists. |
| `cell_line` | Assayed cell line. |
| `alt_sequence` | Alternate-allele sequence when there is exactly one alternate state. |
| `label` | Published binary task label when one exists. |

MPRA keeps source-specific association context. Variant pairs keep the other
three allelic states and their effects. Saturation mutagenesis keeps mutation
and parent-background fields. Their targets retain the assay-native
`log2_skew` and `interaction_log2_skew` names rather than a generic
`effect_size`. No constant or synthetic `split` column is added.

## Recommended Hugging Face layout

Use three dataset repositories because the experimental units and schemas are
different:

| Repository | Splits |
|---|---|
| `<namespace>/siraj-mpra` | `a549`, `hct116`, `hepg2`, `k562`, `sknsh` |
| `<namespace>/siraj-variant-pairs` | `a549`, `hct116`, `hepg2`, `k562`, `sknsh` |
| `<namespace>/siraj-saturation-mutagenesis` | `hepg2`, `k562` |

Group the three repositories in a Hugging Face Collection named **Siraj
regulatory variant datasets**. The split names are experimental cell types,
not machine-learning train/test partitions.

Hugging Face receives the standard trimmed files only. All three datasets
retain every released row while selecting their primary columns. The MPRA view
keeps repeated association contexts and exposes measurement grouping so users
can choose context-rich rows or one representative per assay measurement.
Running the processor with `--full` additionally creates archival
`*-full.parquet` files; those are not uploaded.

All sequence columns contain the designed assay insert only. Synthesis adapters
are absent; see `README.md` for their exact sequences and trimming rule.

Example:

```python
from datasets import load_dataset

k562_mpra = load_dataset("<namespace>/siraj-mpra", split="k562")
k562_pairs = load_dataset("<namespace>/siraj-variant-pairs", split="k562")
k562_sat = load_dataset(
    "<namespace>/siraj-saturation-mutagenesis", split="k562"
)
```
