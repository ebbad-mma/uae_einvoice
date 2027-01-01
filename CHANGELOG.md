# Changelog

All notable changes to this project are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Added
- `checker/`: a free website that checks a UAE e-invoice file in the browser and explains every mistake in plain words (https://ebbad-mma.github.io/uae_einvoice/).
- Customer advances (MoF guidelines, Appendix 5): advance invoice from a Sales Order, **Deduct Advance** on the final invoice, balances that cannot be overdrawn, and one-click setup.
- Freight and other charges as document-level charges, split by VAT category, and additional discounts on Grand Total.
- Transaction types free zone, deemed supply, summary invoice, continuous supply, disclosed agent billing and e-commerce, alone or combined.
- **UAE E-Invoice Readiness** report: missing setup and master data, and a trial run of recent invoices without sending.
- **UAE E-Invoice** page in the menu and on the apps screen.
- **Set Up VAT** in the settings: creates the tax templates on one VAT account, or reuses those that fit.
- Uninstalling removes the scheduled jobs and turns ERPNext's check on negative rates back on.
- Checked on new installs of ERPNext v15 and v16 (24 December 2026): installing before and after the setup wizard, upgrading, uninstalling and reinstalling, following the user guide as an Accounts Manager.
- When A-Cube cannot deliver an e-invoice to the customer's provider, the invoice says so and what to check, while A-Cube keeps trying.
- Received e-invoices that this site sent itself get the status Own Copy instead of Needs Review.
- Sandbox check on 2026-12-29: A-Cube accepted 13 invoices covering an advance and its final invoice, taxed and untaxed charges, a Grand Total discount and the transaction types above.
- When a Sales Invoice is submitted on screen, the e-invoice is checked first. Problems are listed while they can still be fixed; the user can go back or submit anyway.
- The readiness report can reach zero: problems found only on older invoices, which cannot be corrected, are hints. The same problem on several invoices is one line.
- A missing VAT category no longer causes two more, misleading errors.
- In **Deduct Advance**, ticking rows deducts only those; the ticks did nothing before.
- **Deduct Advance** also works on invoices whose prices include VAT.

### Fixed
- An invoice that was issued as an e-invoice could be cancelled, and one cancelled while queued was still sent. Issued invoices now need a credit note; the others get the status Cancelled and are not sent.
- Received files with a byte order mark or an encoding other than UTF-8 could not be processed, nor could files without a taxable amount in the VAT summary.
- A product barcode was not recognised when its Barcode Type was left empty, which ERPNext allows. A valid GTIN now counts without it, and the message says where to add one.
- An issued invoice could still be cancelled in two cases: when the customer had received it but the report to the FTA failed, and when the ASP had stored it but its answer was lost. The first is recorded as **Delivered to Buyer** on the log; for the second the app asks the ASP before cancelling.
- An e-invoice that was waiting when the ASP was changed in Settings was sent through the new ASP but its status was never asked, so it stayed Submitted.
- Switching e-invoicing off did not stop invoices that were already waiting, and Resend still worked. They now wait until it is switched on again.
- The status check kept its database locks until every document was done, which could block payments on those invoices for minutes. It also overwrote changes made while it waited for an answer.
- E-invoice logs could be edited through the API, which lifted the block on cancelling.
- An amended invoice kept the UUID, log and status of the invoice it replaced, and clicking Amend showed "Not found".
- The e-invoice status line appeared twice on the Sales Invoice after cancelling.
- After changing from Sandbox to Production, waiting sandbox invoices would have been sent for real, and invoices accepted by the sandbox could not be issued.
- Opening invoices were sent as new e-invoices.
- Invoices whose prices include VAT often failed `ibr-147-ae`, because ERPNext rounds the price without VAT. The same rule failed when quantity x price ended on half a cent.
- A discount on the total failed validation when the invoice had reverse-charge items. It is now stated on those lines, because PINT AE 1.0.4 and A-Cube disagree about its VAT rate at document level (`docs/spec_conflicts.md` 12).
- A discount on a line of a received e-invoice was missing from the draft's price.
- Lines so cheap that their VAT rounds to zero were reported as charged 0%.
- Descriptions showed `&amp;` for "&", and pasted control characters stopped an invoice.
- Received e-invoices: one that ERPNext refused as a draft stayed at Received and could not be reprocessed; unreadable numbers and over-long values stopped the import; documents with a DOCTYPE are refused.
- A duplicate background job for an invoice that is being sent ended with a database error.
- A received e-invoice stayed at Received for good if the worker stopped just after storing it. The next pull now creates its draft, also while the ASP is down.
- More than 200 e-invoices waiting for a final answer kept newer ones from having their status checked.
- An advance invoice for an order with prices including VAT came out about 5% too low.
- The draft of a received e-invoice could not be deleted. After deleting it, **Reprocess** creates a new one.
- A discount on the total of a received credit note was added instead of subtracted.
- The due date on a received e-invoice was replaced by the supplier's payment terms in ERPNext.
- The draft of a received e-invoice could be some fils off when the supplier's prices have more than two decimals or a line has its own discount. The draft now has the supplier's exact total before VAT, and a comment shows the rounding.
- A received e-invoice with an item name over 140 characters got no draft. Two units with one code, or two tax templates with one VAT category, were flagged for review although the item says which to use.
- Invoices with a line typed without an Item, and price reductions entered as quantity 0 on a credit note, could not be sent.

### Changed
- Exports follow the MoF guidelines V2.1: a customer outside the UAE is no longer enough. The delivery must not be in the UAE and a line must be zero rated, or the user ticks **Export** or the new **Not an Export**. The reason is shown with the invoice type.
- Companies without a TRN: no VAT account is needed, commercial invoices with their TIN are tested, and lines that charge VAT or an override to a tax invoice are blocked with a clear message.
- Fixed on ERPNext v15: one item used on two lines with different VAT treatments got the wrong VAT per line.
- Fixed on ERPNext v15: invoices in a foreign currency with 5% VAT were blocked, because the VAT per line was read in the wrong currency.
- Reviewed against MoF guidelines V2.1 (25 November 2026) and mandatory fields V1.1 (28 October 2026); see `docs/specs/VERSIONS.md`.

### Added
- A-Cube adapter (`asp/acube.py`): login with a cached, encrypted token, sending of invoices and credit notes, status including FTA reporting, rejection reasons, and received documents. It looks for an earlier copy before sending, so a lost answer does not lead to a duplicate. Tested against the A-Cube sandbox on 2026-12-29: invoice, credit note, repeated send, validation errors and receiving. Not yet tested there: a rejection by the recipient, and webhooks.
- A-Cube webhook (`asp/acube_webhook.py`) and the **Webhook Token** setting. Events only trigger a lookup; their content is never trusted.
- PINT AE generation: intermediate model (`einvoice/model.py`), UBL 2.1 serializer with the separate Invoice and CreditNote element orders (`einvoice/serializer.py`), and ERPNext mapping (`einvoice/mapping.py`) that collects every problem into one error.
- Validation: UBL 2.1 XSD (lxml) and both PINT AE 1.0.4 Schematrons (Saxon, XSLT 2.0). 29 of the 30 official examples pass; the 30th fails the XSD (spec_conflicts.md 10).
- Type decision 380/480/381/81 with reason and validated override; AED line amounts through one `to_aed()` function.
- Blocks with clear messages: reverse charge without GTIN, UOM without code, VAT rounding over 0.02, debit notes, write-offs.
- Tests: serializer golden tests against official examples; end-to-end mapping tests on real invoices for every v1 scenario; later scenarios as skipped tests. Test sites are bootstrapped through the setup wizard as a UAE company.

- Golden files for 11 ERPNext-built scenarios, normalised (names, dates, UUIDs) and shared by v15 and v16.
- Pre-send check on the VAT ERPNext actually computed per line: blocks zero-rated, exempt, out-of-scope and reverse-charge lines that carry VAT, and standard lines not at 5%, naming the item and tax row.
- `docs/upstream_issues.md`: reproduction of ERPNext's UAE templates charging 5% on zero-rated items.
- `scripts/start-test-env.sh`: starts the Redis servers both benches need for tests.

- Outbound flow: submitting a Sales Invoice only creates the log, assigns the UUID and enqueues a job after commit; it never blocks or fails the submission. The job maps, validates, stores the XML and report, and sends through the adapter.
- Retries with exponential backoff for transient ASP errors; data errors and permanent ASP errors fail without retry; a lost job is re-enqueued after 15 minutes; an unexpected error fails the log and writes the Error Log.
- Scheduler (every 5 minutes): retry due logs and poll Submitted logs; one bad log does not stop the rest.

- Sales Invoice form: e-invoice status banner (type, ASP reference, retries, errors) with buttons View e-invoice XML (with validation result and download), Resend, Send e-invoice (for invoices submitted before enabling) and Open Log; refreshes live when the background job changes the status.
- Log list indicators by status, standard filters on status, direction, company and document type; log form buttons View XML, Resend, Open document.
- Resend and Send are limited to Accounts Manager, E-Invoice Manager and System Manager (checked on the server); View XML needs read permission on the invoice.

- Inbound e-invoices: pulled from the ASP every 5 minutes, stored with their XML (committed before acknowledging), validated, and turned into **draft** Purchase Invoices (never submitted). Supplier matched by Peppol endpoint, TRN or TIN (never created automatically); items by supplier part number or GTIN, else the fallback item; units by UN/ECE code; VAT category by Item Tax Template; totals and VAT compared with the document. Everything unmatched is listed in Review Notes on the log and the draft. Credit notes become draft returns against the original bill. Duplicates are not created twice. Reprocess after fixing master data.
- Inbound log statuses Received, Needs Review and Draft Created; Purchase Invoice banner with the review notes.
- Spec snapshot kept local (`scripts/fetch-specs.sh` reproduces it from the checksums in `docs/specs/VERSIONS.md`); `NOTICE` for the bundled third-party files.

- Readable e-invoice ("UAE E-Invoice" print format on the log, default for it): rendered from the stored XML, not from ERPNext data, for sent and received e-invoices, laid out like the MoF guidelines sample (12.1); prints and exports to PDF on v15 and v16. Supplier-provided text is always escaped. Buttons "Print e-invoice" on the Sales Invoice and "Print received e-invoice" on drafts from received e-invoices.

- `docs/user_guide.md`: setup (company, VAT, items, units, customers, ASP) and daily use (sending, credit notes, receiving, printing, error messages, limitations).
- Settings warn when Accounts Settings > Round Tax Amount Row-wise is on (it makes VAT exceed the 0.02 tolerance on invoices with many small lines).
- Transaction types other than Export are blocked with a clear message until they are built and tested.

- Licensing: the app is GPL-3 (`LICENSE`); the bundled Peppol PINT AE resources carry the Apache 2.0 licence text, and `NOTICE` credits OpenPeppol and the UAE Peppol Authority with version and source.

### Fixed
- UOM codes were not seeded for UOMs created after install (v16) or by the v15 setup wizard (`db_insert`).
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
