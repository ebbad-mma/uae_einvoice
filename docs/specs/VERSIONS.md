# Spec versions

The specification files themselves are **not in git**. To get them, run:

```bash
scripts/fetch-specs.sh
```

It downloads every file listed below into `docs/specs/` and checks it against the SHA-256 recorded here. A published update will fail that check on purpose: download it, review what changed, and update this file.

The app does not need `docs/specs/` at runtime. The code lists, compiled Schematron and UBL schemas it uses are copied into `uae_einvoice/resources/` (see `NOTICE`). Tests that compare against the official PINT AE examples skip when the examples have not been downloaded.

Everything in `docs/specs/` was downloaded on **2026-10-14**. The mapping and the validators are built only against these files. If a spec is updated, download it again, record the new version here, and diff the extracted tables.

## UAE Ministry of Finance

| File | Version stated inside the document | Source URL | SHA-256 |
|---|---|---|---|
| `mof/UAE-Electronic-Invoicing-Guidelines_V-1.0-23Feb2026.pdf` (51 pages) | **V 1.1, dated 01 June 2026** (see note) | https://mof.gov.ae/wp-content/uploads/2026/02/UAE-Electronic-Invoicing-Guidelines_V-1.0-23Feb2026.pdf | `f84f452ae1fe9db6cf7af9bb894e5652c72f08fff44018208f9e9874f5b061bf` |
| `mof/UAE-Electronic-Invoice-mandatory-fields_V-1.0-23Feb2026.pdf` (16 pages) | V 1.0, dated 23 February 2026 | https://mof.gov.ae/wp-content/uploads/2026/02/UAE-Electronic-Invoice-mandatory-fields_V-1.0-23Feb2026.pdf | `586a462f9bd87deb7b30645276d3a9cc97cc8061374e2c1b767eb7706a9975b3` |

Note: the guidelines URL and file name say V1.0 / 23 Feb 2026, but the document served at that URL is **V1.1, dated 01 June 2026**. MoF appears to have replaced the file without renaming it. Always go by the version printed inside the document.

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
