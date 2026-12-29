# Spec versions

The specification files themselves are **not in git**. To get them, run:

```bash
scripts/fetch-specs.sh
```

It downloads every file listed below into `docs/specs/` and checks it against the SHA-256 recorded here. A published update will fail that check on purpose: download it, review what changed, and update this file.

The app does not need `docs/specs/` at runtime. The code lists, compiled Schematron and UBL schemas it uses are copied into `uae_einvoice/resources/` (see `NOTICE`). Tests that compare against the official PINT AE examples skip when the examples have not been downloaded.

The MoF documents were downloaded on **2026-12-29**, everything else in `docs/specs/` on **2026-10-14** (the PINT AE archive was checked again on 2026-12-29 and is unchanged). The mapping and the validators are built only against these files. If a spec is updated, download it again, record the new version here, and diff the extracted tables.

## UAE Ministry of Finance

| File | Version stated inside the document | Source URL | SHA-256 |
|---|---|---|---|
| `mof/UAE-Electronic-Invoicing-Guidelines_V2.1-25Nov2026.pdf` (59 pages) | **V 2.1, dated 25 November 2026** | https://mof.gov.ae/wp-content/uploads/2026/10/UAE-Electronic-Invoicing-Guidelines_En.pdf | `bed76e6cab7f3893a6ff9b0c190a15f8775e20cfcf893339e1bb75a861f7c5fb` |
| `mof/UAE-Electronic-Invoice-mandatory-fields_V1.1-28Oct2026.pdf` (16 pages) | **V 1.1, dated 28 October 2026** | https://mof.gov.ae/wp-content/uploads/2026/10/UAE-Electronic-Invoice-Mandatory-Field-Requirements.pdf | `cc7090af816eb35e7d205328de0fc245df0d682f5e9b90f1c682526b52394c88` |

The file names carry the version here, because MoF's own names do not, and MoF has replaced a file without renaming it before. Always go by the version printed inside the document.

### Reviewed on 2026-12-29

Previous versions: guidelines V 1.1 (01 June 2026) and mandatory fields V 1.0 (23 February 2026).

- **Mandatory fields V 1.1:** the same fields as V 1.0 (51 for a tax invoice, 49 for a commercial invoice). Only the legal references and the layout changed.
- **Guidelines V 2.1:** new Appendix 6 (section 18) on taxpayer and buyer identification, invoice types and exports; an extended Appendix 5 on advances and retention; section 6.3.4 on healthcare. The section numbers used in our documents are unchanged.
  - Exports (18.2.2): the customer's location alone does not make an export. **Applied** (field_mapping.md Q-4).
  - 380 and 480 (18.3.1), sellers without a VAT TRN (18.1.1). **Applied** (Q-3).
  - Foreign buyers' legal registration numbers (18.2.1): conflicts with the validator. **Not applied**, see spec_conflicts.md 11.
  - Advances (Appendix 5): a separate 380 for the advance, then a final invoice for the outstanding amount that refers to it. **Not built yet**; allocated advances stay blocked.
  - Excluded transactions (chapter 7): **no automatic check**. Use "e-invoicing not applicable" on the customer.

Plain-text extractions (`pdftotext -layout`) are kept next to the PDFs as `.txt` so they can be searched.

## Peppol PINT AE Billing (invoice and credit note)

| Item | Value |
|---|---|
| Specification | PINT AE Billing **1.0.4**, status Final |
| Release date (release notes) | 2026-06-02 |
| Site build date (footer) | 29 Jul 2026, PDK 1.4.4 |
| Based on | PINT General 1.1.3 |
| Specification identifier (IBT-024) | `urn:peppol:pint:billing-1@ae-1` |
| Source | https://docs.peppol.eu/poac/ae/pint-ae/ (the current published release, not "upcoming") |
| Resources zip | https://docs.peppol.eu/poac/ae/pint-ae/resources.zip, SHA-256 `1e8b0bd595c672ac9d6fc886ddd0eb8027cb39a1d26bebdcb1ada37b7eee491f` |

The zip is extracted into `pint-ae/`:

- `trn-invoice/`, `trn-creditnote/`: `codelist/*.gc` (genericode), `schematron/*.sch` plus precompiled `*.xslt`, `example/*.xml`
- `common/docs/`: `bis.pdf`, `compliance.pdf`, `specialized-release-notes.pdf`

The Schematrons use `queryBinding="xslt2"`, so validation needs an XSLT 2.0 processor (Saxon). lxml only supports XSLT 1.0.

`pint-ae/extracted/` (local only) holds tables generated from the published HTML pages (semantic model and syntax binding) and from the jurisdiction Schematron, with `docs/specs/tools/parse_pint_html.py`. They are not normative.

`pint-ae/site/` (local only) is a partial HTML mirror of the documentation site.

PINT AE Self-Billing (`pint-ae-sb`, also 1.0.4) is **out of scope** and was not downloaded.

## OASIS UBL 2.1

| Item | Value |
|---|---|
| Version | UBL 2.1, OASIS Standard (os-UBL-2.1) |
| Source | https://docs.oasis-open.org/ubl/os-UBL-2.1/UBL-2.1.zip |
| Zip SHA-256 | `60b80d76394a8a2add90723ecb8e0e2e9d826775de9749df37a72d60703f86ed` |
| Kept | `ubl-2.1/xsd/` (all schemas, entry points `xsd/maindoc/UBL-Invoice-2.1.xsd` and `UBL-CreditNote-2.1.xsd`) and `UBL-2.1.html` |

The 58 MB zip itself was deleted after extraction; its checksum is kept in `ubl-2.1/UBL-2.1.zip.sha256`.
