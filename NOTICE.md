# Data, code, and rights notices

Rights are component-specific; there is no single license that replaces all
rows in this matrix.

| Component | Use in this repository | Rights/terms | Effect on generated outputs |
|---|---|---|---|
| Siraj-Processing code | Python and shell implementation in this repository | MIT; see `LICENSE` | Covers this repository's code, not upstream data. |
| Zenodo record `15297965` | MPRA measurements, variant-pair measurements, saturation measurements, and saturation sequences | CC BY-NC 4.0 | All generated Parquets contain Zenodo-derived data and remain subject to attribution and non-commercial terms. |
| Official Nature supplementary files | MPRA allele oligos (Table 2), variant-pair oligos (Table 18), and adapter provenance (Table 31) | CC BY 4.0 | MPRA and variant-pair Parquets combine these sequences with Zenodo measurements and must satisfy both source licenses. The processing manifest also records limited Table 31 provenance. |
| Authors' released analysis code | Consulted as documentation of published table definitions | GPL-3.0 | No upstream GPL code is copied into this repository. Consulting it does not replace the licenses on data or this implementation. |

The generated saturation Parquets derive from the Zenodo measurement and
sequence tables only and are subject to CC BY-NC 4.0. Generated MPRA and
variant-pair Parquets combine CC BY-NC 4.0 Zenodo content with CC BY 4.0
supplementary content; downstream use must honor both rather than treating the
more restrictive label as a universal relicensing.

Sources:

- Siraj et al., *Functional dissection of complex trait variants at
  single-nucleotide resolution*, Nature (2026),
  <https://doi.org/10.1038/s41586-026-10121-6>.
- Zenodo record [`15297965`](https://zenodo.org/records/15297965).

This notice records source terms and is not legal advice.
