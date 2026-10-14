# Changelog

All notable changes to this project are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Added
- App scaffold (`uae_einvoice`) for Frappe/ERPNext v15 and v16, installable on both.
- DocTypes: `UAE E-Invoice Settings` (single, with per-company and VAT-account tables, encrypted credentials, retry policy), `UAE E-Invoice Log`.
- Custom fields (fixtures) on Company, Customer, Supplier, Address, Item, Item Tax Template, Sales Taxes and Charges Template, UOM, Mode of Payment and Sales Invoice; role `E-Invoice Manager`. TRN reuses the standard `tax_id`.
- ASP adapter interface (`BaseASPAdapter`), adapter registry through the `uae_einvoice_asp_adapters` hook, and `MockASPAdapter` (accept, reject, pending, delayed accept, timeout, flaky, auth error; idempotent on UUID).
- Compatibility layer: item-wise tax for v15 (JSON, document currency) and v16 (child table, company currency); test base class.
- PINT AE code lists shipped with the app, normalised to Latin characters on load.
- UN/ECE unit codes seeded for standard ERPNext UOMs (only where empty).
- TRN/TIN/endpoint format validation on Company, Customer and Supplier.
- Spec snapshot in `docs/specs/`: MoF e-invoicing guidelines (V1.1) and mandatory fields list (V1.0), PINT AE Billing 1.0.4 resources (code lists, Schematron, examples), OASIS UBL 2.1 XSDs. Versions and checksums are in `docs/specs/VERSIONS.md`.
- `docs/field_mapping.md`: mapping from ERPNext v15/v16 to PINT AE, approved with the decisions recorded in section 16.
- `docs/spec_conflicts.md`: inconsistencies in the published specs, with evidence, for the ASP and the UAE Peppol Authority.
