# Field mapping: ERPNext to PINT AE

Status: **approved 2026-10-14** with the decisions in section 16. Spec conflicts that need raising externally are tracked in [`spec_conflicts.md`](spec_conflicts.md).

Sources, all listed with versions in [`specs/VERSIONS.md`](specs/VERSIONS.md):

- **PINT AE**: PINT AE Billing 1.0.4. This covers the semantic model, the syntax binding, the code lists, the jurisdiction Schematron (`PINT-jurisdiction-aligned-rules.sch`) and the shared PINT Schematron (`PINT-UBL-validation-preprocessed.sch`).
- **MoF-M**: MoF "Mandatory Fields" V1.1, dated 28 October 2026. Row numbers are written `T#` for section 4.1 (electronic Tax Invoice) and `C#` for section 4.2 (Commercial Invoice).
- **MoF-G**: MoF "Electronic Invoicing Guidelines" V2.1, dated 25 November 2026.
- **ERPNext**: checked against the source of ERPNext 15.111.0 and 16.28.0.

When the text of a rule and its Schematron `test` disagree, this document follows the `test`, because that is what an ASP's validator runs. See C-8.

## How to read the tables

| Column | Meaning |
|---|---|
| BT | PINT AE business term ID (`IBT-` is the shared PINT model, `BTAE-` is UAE-specific) |
| Card | PINT AE cardinality |
| MoF | Row in the MoF mandatory list: `T` = tax invoice, `C` = commercial invoice, `-` = not listed |
| UBL | Path under `Invoice` or `CreditNote` (abbreviated) |
| Source | Where the value comes from. Shorthand: `SI` = Sales Invoice, `SII` = Sales Invoice Item, `Co` = Company, `Cu` = Customer, `CoAddr` / `CuAddr` / `ShipAddr` = the Address linked from `SI.company_address` / `SI.customer_address` / `SI.shipping_address_name`, `Set` = UAE E-Invoice Settings (per-company row) |
| St | Source status: **ERP** = standard field on v15 and v16, **DER** = derived/computed, **CONST** = fixed by spec, **SET** = configured in Settings, **CF** = new custom field (fixture), **GAP** = no source, not emitted in v1, **Q** = blocked on a question below |

"Required when" lists the rule IDs that make a 0..1 field mandatory in a particular situation.

---

## 1. Document type selection

PINT AE allows four type codes (UNCL1001 subsets in the code lists):

| Code | Name in code list | MoF-G category | Used for |
|---|---|---|---|
| 380 | Commercial invoice (UNCL1001 name) | Electronic **Tax** Invoice | `SI.is_return = 0` and the seller issues a tax invoice |
| 480 | Invoice out of scope of tax | **Commercial** Invoice (MoF-G 10.2.1) | `SI.is_return = 0` and no tax invoice is required |
| 381 | Credit note | Electronic Tax Credit Note | `SI.is_return = 1` against a 380 |
| 81 | Credit note related to goods or services | Electronic (commercial) Credit Note | `SI.is_return = 1` against a 480 |

Note that UNCL1001 calls 380 a "Commercial invoice", but in PINT AE 380 is the **tax** invoice. The non-tax "Commercial Invoice" in MoF terms is 480 (confirmed by the `Commercial invoice.xml` example).

Constraints from the Schematron:

- `ibr-151-ae`: a 380/381 must have at least one line whose category is not E or O.
- `ibr-122-ae`: in a 480/81, every tax category must be E, O or Z.

**Derivation (decided, Q-3):**

- **380** if the seller is VAT-registered (`Co.tax_id` set and valid) and at least one line is S or Z. Lines with AE (reverse charge) or N also count, since a reverse-charge supply is a taxable supply and the spec's reverse-charge example is a 380. This is my reading of the decision; flag it if you disagree.
- **480** if every line is E or O.
- **480** if the seller has no TRN and its lines are E, O or Z. S, AE and N lines are blocked for such a seller, because it cannot charge VAT or issue a tax invoice (`ibr-122-ae`, `ibr-134-ae`, MoF-G 18.1.1 and 18.3.1).
- A return copies the family of the invoice it reverses (380→381, 480→81).

The chosen code and the reason are stored on read-only fields on the Sales Invoice (`uae_invoice_type_code`, `uae_invoice_type_reason`). A manual override (`uae_invoice_type_override`) is allowed, but the overridden document still has to pass `ibr-151-ae`, `ibr-122-ae` and the rest of the validation before it is sent.

ERPNext debit notes (`SI.is_debit_note = 1`) have no PINT AE Billing type code. See Q-13.

---

## 2. Header

| BT | Name | Card | MoF | UBL | Source | St | Required when / notes |
|---|---|---|---|---|---|---|---|
| IBT-024 | Specification identifier | 1..1 | T8 C8 | `cbc:CustomizationID` | `urn:peppol:pint:billing-1@ae-1` | CONST | `aligned-ibrp-001-ae` |
| IBT-023 | Business process type | 1..1 | T7 C7 | `cbc:ProfileID` | `urn:peppol:bis:billing` | CONST | `aligned-ibrp-002-ae` |
| BTAE-02 | Invoice transaction type code | 1..1 | T5 C5 | `cbc:ProfileExecutionID` | 8 flag positions built from 8 Check CFs on SI (`uae_flag_free_zone`, `..._deemed_supply`, `..._margin_scheme`, `..._summary`, `..._continuous`, `..._agent_billing`, `..._ecommerce`, `..._export`) | CF, Q | `ibr-154-ae`: `^[01]{8}$`. Each flag pulls in further required fields (section 10). Q-4 |
| IBT-001 | Invoice number | 1..1 | T1 C1 | `cbc:ID` | `SI.name` | ERP | |
| BTAE-07 | Unique Identifier Number | 1..1 | - | `cbc:UUID` | uuid4, generated once, stored on SI CF `uae_einvoice_uuid` (read-only) | CF, Q | `ibr-193-ae`. MoF-G 5.2 #7 says the ASP generates it. Q-2 |
| IBT-002 | Invoice issue date | 1..1 | T2 C2 | `cbc:IssueDate` | `SI.posting_date` | ERP | |
| IBT-168 | Invoice issue time | 0..1 | - | `cbc:IssueTime` | `SI.posting_time` + `+04:00` | ERP | Optional. All 1.0.4 examples include the timezone |
| IBT-003 | Invoice / credit note type code | 1..1 | T3 C3 | `cbc:InvoiceTypeCode` / `cbc:CreditNoteTypeCode` | Section 1 | DER, Q | |
| IBT-009 | Payment due date | 0..1 | T6 C6 | `cbc:DueDate` | `SI.due_date` | ERP | `ibr-127-ae`: required when payable > 0, except 381/81 and deemed supply |
| IBT-022 | Invoice note | 0..1 | - | `cbc:Note` | `SI.remarks` (plain text) | ERP | `ibr-160-ae`: required when frequency = OTH. MoF-G 10.5.1: RCM invoices need a narrative (Q-19) |
| IBT-007 | VAT point date | 0..1 | - | `cbc:TaxPointDate` | CF `SI.uae_vat_point_date` | CF | Optional. `ibr-141-ae`: must be before the issue date. `ibr-124-ae`: not allowed on credit notes |
| IBT-005 | Invoice currency code | 1..1 | T4 C4 | `cbc:DocumentCurrencyCode` | `SI.currency` | ERP | |
| IBT-006 | Tax accounting currency | 0..1 | - | `cbc:TaxCurrencyCode` | `AED` when `SI.currency != AED` | DER | `ibr-140-ae` (must be AED), `ibr-175-ae`, MoF-G 12.2 #17 |
| BTAE-04 | Currency exchange rate | 0..1 | - | `cac:TaxExchangeRate/cbc:CalculationRate` | `SI.conversion_rate` (requires company currency = AED, Q-15) | ERP | `ibr-159-ae`: required when currency != AED. `ibr-002-ae`: at most 6 decimals. Also emit `SourceCurrencyCode` = IBT-005 and `TargetCurrencyCode` = AED (`ibr-153-ae`) |
| BTAE-20 | Total with VAT in AED | 0..1 | - | `cac:AdditionalDocumentReference[DocumentTypeCode="aedtotal-incl-vat"]/cbc:DocumentDescription`, with `cbc:ID` = `AED` | `SI.base_grand_total` (pre-rounding, see section 8) | DER, Q | `ibr-175-ae`: required when currency != AED. Format conflict, Q-6 |
| IBT-019 | Buyer accounting reference | 0..1 | - | `cbc:AccountingCost` | - | GAP | |
| IBT-010 | Buyer reference | 0..1 | - | `cbc:BuyerReference` | `SI.po_no` | ERP | Optional |
| IBT-013 | Purchase order reference | 0..1 | - | `cac:OrderReference/cbc:ID` | `SI.po_no` | ERP | Optional |
| IBT-014 | Sales order reference | 0..1 | - | `cac:OrderReference/cbc:SalesOrderID` | `SII.sales_order` (only when one SO for the whole invoice) | DER | Optional |
| IBG-14 | Invoicing period | 0..1 | - | `cac:InvoicePeriod` | `SI.from_date` / `SI.to_date` | ERP | `ibr-138-ae`: required for summary invoices |
| BTAE-06 | Frequency of billing | 0..1 | - | `cac:InvoicePeriod/cbc:Description` | CF `SI.uae_billing_frequency` (FreqBilling list: DLY WKY Q15 MTH Q45 Q60 QTR YRL HYR OTH) | CF | `ibr-005-ae` |
| IBG-03 | Preceding invoice reference | 0..n | - | `cac:BillingReference/cac:InvoiceDocumentReference` | `SI.return_against` (ID) + its `posting_date` (IBT-026) | ERP | `ibr-055-ae`: required on 381/81 unless the reason is VD. Also see advances, Q-8 |
| IBT-012 | Contract reference | 0..1 | - | `cac:ContractDocumentReference/cbc:ID` | - | GAP | |
| BTAE-05 | Contract value | 0..1 | - | `.../cbc:DocumentDescription` | - | GAP | MoF-G 12.2 #18 |
| BTAE-21 | Customs reference number | 0..1 | - | `cac:StatementDocumentReference/cbc:ID` | CF `SI.uae_customs_ref` | CF | Optional (exports) |
| IBT-011 | Project reference | 0..1 | - | `cac:ProjectReference/cbc:ID` | `SI.project` | ERP | Optional |
| IBT-016 | Despatch advice reference | 0..1 | - | `cac:DespatchDocumentReference/cbc:ID` | `SII.delivery_note` (only when there is one) | DER | Optional |

## 3. Seller (Company)

| BT | Name | Card | MoF | UBL (under `AccountingSupplierParty/Party`) | Source | St | Required when / notes |
|---|---|---|---|---|---|---|---|
| IBT-034 | Seller electronic address | 1..1 | T11 C11 | `cbc:EndpointID` | Seller TIN: CF `Co.uae_tin`, else the first 10 digits of `Co.tax_id` | DER | MoF-M glossary: TIN = first 10 digits of TRN. MoF-G: participant ID = 0235 + TIN |
| IBT-034-1 | Scheme identifier | 1..1 | T12 C12 | `cbc:EndpointID/@schemeID` | `0235` | CONST | |
| IBT-031 | Seller VAT identifier (TRN) | 0..1 | T15 | `cac:PartyTaxScheme[TaxScheme/ID="VAT"]/cbc:CompanyID` | `Co.tax_id` (or `SI.company_tax_id`, fetched by ERPNext) | ERP, Q | `ibr-134-ae`: required unless 480/81. `ibr-132-ae`: 15 digits, starts with 1, ends with 03. Q-1 |
| IBT-031-1 | Tax scheme code | 1..1 | T16 | `.../cac:TaxScheme/cbc:ID` | `VAT` | CONST | |
| IBT-032 | Seller tax registration identifier (TIN) | 0..1 | C15 | `cac:PartyTaxScheme[TaxScheme/ID!="VAT"]/cbc:CompanyID` | CF `Co.uae_tin` | CF | For sellers without a TRN. `ibr-148-ae`: `^1\d{9}$`. The example uses TaxScheme ID `TIN` (`ibr-178-ae`: must not be VAT) |
| IBT-027 | Seller name | 1..1 | T10 C10 | `cac:PartyLegalEntity/cbc:RegistrationName` | `Co.company_name` | ERP | Must be the registered legal name |
| IBT-028 | Seller trading name | 0..1 | - | `cac:PartyName/cbc:Name` | - | GAP | |
| IBT-030 | Seller legal registration identifier | 0..1 | T13 C13 | `cac:PartyLegalEntity/cbc:CompanyID` | CF `Co.uae_legal_reg_id` | CF | `ibr-150-ae`: required when the endpoint scheme is 0235, so in practice always |
| BTAE-15 | Seller legal registration identifier type | 0..1 | T14 C14 | `.../cbc:CompanyID/@schemeAgencyID` | CF `Co.uae_legal_reg_type` (TL, EID, PAS, CD) | CF | `ibr-181-ae`, `ibr-173-ae` |
| BTAE-12 | Authority name | 0..1 | - | `.../cbc:CompanyID/@schemeAgencyName` | CF `Co.uae_legal_reg_authority` | CF | `ibr-172-ae`: required when the type is TL. MoF-G 12.2 #20: free text, no code list |
| BTAE-18 | Passport issuing country | 0..1 | - | `.../cbc:CompanyID/@schemeAgencyName` | CF `Co.uae_passport_country` (Link Country, emit ISO code) | CF | `ibr-012-ae`, `ibr-013-ae` |
| IBT-033 | Seller additional legal information | 0..1 | - | `cac:PartyLegalEntity/cbc:CompanyLegalForm` | - | GAP | |
| IBT-035 | Seller address line 1 | 1..1 | T17 C17 | `cac:PostalAddress/cbc:StreetName` | `CoAddr.address_line1` | ERP | `ibr-143-ae` |
| IBT-036 | Seller address line 2 | 0..1 | - | `cbc:AdditionalStreetName` | `CoAddr.address_line2` | ERP | |
| IBT-037 | Seller city | 1..1 | T18 C18 | `cbc:CityName` | `CoAddr.city` | ERP | |
| IBT-038 | Seller post code | 0..1 | - | `cbc:PostalZone` | `CoAddr.pincode` | ERP | |
| IBT-039 | Seller country subdivision | 1..1 | T19 C19 | `cbc:CountrySubentity` | Emirate code. See section 9 | CF, Q | `ibr-128-ae`: for AE must be AUH, DXB, SHJ, UAQ, FUJ, AJM or RAK. Q-17 |
| IBT-040 | Seller country code | 1..1 | T20 C20 | `cac:Country/cbc:IdentificationCode` | `upper(Country[CoAddr.country].code)` | ERP | MoF-M: AE for UAE sellers |
| IBG-06 | Seller contact (name, phone, email) | 0..1 | - | `cac:Contact/*` | `Co.phone_no`, `Co.email` | ERP | Optional |

## 4. Buyer (Customer)

| BT | Name | Card | MoF | UBL (under `AccountingCustomerParty/Party`) | Source | St | Required when / notes |
|---|---|---|---|---|---|---|---|
| IBT-049 | Buyer electronic address | 1..1 | T22 C22 | `cbc:EndpointID` | CF `Cu.uae_peppol_endpoint`. If empty, use a predefined endpoint (section 9) | CF, Q | MoF-G 10.2.2, 10.4 #2, 10.4 #8 |
| IBT-049-1 | Scheme identifier | 1..1 | T23 C23 | `cbc:EndpointID/@schemeID` | CF `Cu.uae_peppol_scheme`, default `0235` | CF | Foreign buyers on Peppol use their own scheme (the Exports example uses `0151`) |
| IBT-048 | Buyer VAT identifier (TRN) | 0..1 | T24 | `cac:PartyTaxScheme/cbc:CompanyID` | `SI.tax_id` (snapshot), else `Cu.tax_id` | ERP | `ibr-103-ae`: required on RCM lines. `ibr-132-ae` format when the buyer address is AE. `ibr-179-ae`: at most once |
| IBT-048-1 | Tax scheme code | 1..1 | T25 | `.../cac:TaxScheme/cbc:ID` | `VAT` | CONST | |
| IBT-046 | Buyer identifier | 0..1 | - | `cac:PartyIdentification/cbc:ID` | CF `Cu.uae_tin` | CF | `ibr-135-ae`: either IBT-046 or IBT-048 is required for a non-export invoice to a predefined `99...` endpoint |
| IBT-044 | Buyer name | 1..1 | T21 C21 | `cac:PartyLegalEntity/cbc:RegistrationName` | `SI.customer_name` | ERP | |
| IBT-045 | Buyer trading name | 0..1 | - | `cac:PartyName/cbc:Name` | - | GAP | |
| IBT-047 | Buyer legal registration identifier | 0..1 | C24 | `cac:PartyLegalEntity/cbc:CompanyID` | CF `Cu.uae_legal_reg_id` | CF | `ibr-136-ae`: required on 480/81. `ibr-149-ae`: required for a 0235 endpoint that does not start with 1 or 9 and has no VAT ID |
| BTAE-16 | Buyer legal registration identifier type | 0..1 | C25 | `.../cbc:CompanyID/@schemeAgencyID` | CF `Cu.uae_legal_reg_type` | CF | `ibr-180-ae`, `ibr-183-ae` |
| BTAE-11 | Authority name | 0..1 | - | `.../@schemeAgencyName` | CF `Cu.uae_legal_reg_authority` | CF | `ibr-101-ae`: required when the type is TL |
| BTAE-19 | Passport issuing country | 0..1 | - | `.../@schemeAgencyName` | CF `Cu.uae_passport_country` | CF | `ibr-010-ae`, `ibr-011-ae` |
| IBT-050 | Buyer address line 1 | 1..1 | T26 C26 | `cac:PostalAddress/cbc:StreetName` | `CuAddr.address_line1` | ERP | `ibr-144-ae` |
| IBT-051 | Buyer address line 2 | 0..1 | - | `cbc:AdditionalStreetName` | `CuAddr.address_line2` | ERP | |
| IBT-052 | Buyer city | 1..1 | T27 C27 | `cbc:CityName` | `CuAddr.city` | ERP | |
| IBT-053 | Buyer post code | 0..1 | - | `cbc:PostalZone` | `CuAddr.pincode` | ERP | |
| IBT-054 | Buyer country subdivision | 1..1 | T28 C28 | `cbc:CountrySubentity` | AE: emirate code (section 9). Elsewhere: `CuAddr.state` | CF, Q | `ibr-128-ae` for AE. Non-AE buyers with no state: Q-17 |
| IBT-055 | Buyer country code | 1..1 | T29 C29 | `cac:Country/cbc:IdentificationCode` | `upper(Country[CuAddr.country].code)` | ERP | |
| IBG-09 | Buyer contact | 0..1 | - | `cac:Contact/*` | `SI.contact_display`, `SI.contact_mobile`, `SI.contact_email` | ERP | Optional |

## 5. Other parties, delivery and payment

| BT | Name | Card | UBL | Source | St | Required when / notes |
|---|---|---|---|---|---|---|
| BTAE-01 | Beneficiary ID | 0..1 | `cac:BuyerCustomerParty/cac:Party/cac:PartyIdentification/cbc:ID` | CF `SI.uae_beneficiary_id`, defaulting to the buyer's TRN/TIN (MoF-G 12.2 #26) | CF | `ibr-007-ae`: required for free zone |
| BTAE-14 | Principal ID | 0..1 | `cac:SellerSupplierParty/cac:Party/cac:PartyIdentification/cbc:ID` | CF `SI.uae_principal_trn` | CF | `ibr-137-ae`: required for agent billing. `ibr-176-ae`: must differ from IBT-031 |
| IBG-10 | Payee | 0..1 | `cac:PayeeParty` | - | GAP | |
| IBG-11 | Seller tax representative | 0..1 | `cac:TaxRepresentativeParty` | - | GAP | |
| IBT-072 | Actual delivery date | 0..1 | `cac:Delivery/cbc:ActualDeliveryDate` | - | GAP | |
| IBG-15 | Deliver-to address (IBT-075, 076, 077, 078, 079, 080, 165) | 0..1 | `cac:Delivery/cac:DeliveryLocation/cac:Address` | `ShipAddr.*` (same rules as the buyer address) | ERP | `ibr-142-ae` (e-commerce), `ibr-152-ae` (exports with a non-AE delivery country): line 1, city and subdivision are required |
| IBT-070 | Deliver to party name | 0..1 | `cac:Delivery/cac:DeliveryParty/cac:PartyName/cbc:Name` | `ShipAddr.address_title` | ERP | Optional |
| BTAE-22 | Incoterms | 0..1 | `cac:Delivery/cac:DeliveryTerms/cbc:ID` | `SI.incoterm` (Link Incoterm; exists on v15 and v16) | ERP | `ibr-196-ae`: if `DeliveryTerms` is emitted it must have an ID, so emit it only when `SI.incoterm` is set |
| IBT-081 | Payment means type code | 1..1 in group | `cac:PaymentMeans/cbc:PaymentMeansCode` | POS: CF `Mode of Payment.uae_payment_means_code` for each `SI.payments` row. Credit sales: default from `Set` | CF, SET, Q | T9 C9. `ibr-191-ae`: required except 381/81 and deemed supply. UNCL4461 code list. Q-12 |
| IBT-082 | Payment means text | 0..1 | `.../cbc:PaymentMeansCode/@name` | Mode of Payment name | ERP | |
| IBT-084 | Payment account identifier | 1..1 in group | `cac:PaymentMeans/cac:PayeeFinancialAccount/cbc:ID` | IBAN, else account number, of the company Bank Account chosen in `Set` | SET | `ibr-192-ae`: required when the code is 30 (credit transfer) |
| IBT-083 | Remittance information | 0..n | `cac:PaymentMeans/cbc:PaymentID` | `SI.name` | DER | Optional |
| IBG-33 | Invoice terms (IBT-020 note, IBT-176 amount, IBT-177 due date) | 0..n | `cac:PaymentTerms` | `SI.payment_schedule` rows | ERP | Optional. MoF-G 12.2 #22 (multiple payment dates) |

## 6. Document-level allowances and charges

ERPNext stores a document discount in `SI.discount_amount` / `SI.additional_discount_percentage` and spreads it across the item `net_amount` values. PINT AE wants the line net amount to equal quantity times net price (`ibr-147-ae`). The proposal is therefore:

- Line net amounts use the **pre-document-discount** amount (`SII.amount`).
- The document discount becomes one IBG-20 allowance **per VAT category and rate**. Each allowance amount is the sum of `SII.amount - SII.net_amount` for the lines in that category, so the per-category taxable amounts match ERPNext's own net amounts.

| BT | Name | Card | UBL | Source | St | Notes |
|---|---|---|---|---|---|---|
| IBT-092 | Document level allowance amount | 1..1 | `cac:AllowanceCharge[ChargeIndicator=false]/cbc:Amount` | per category: `sum(SII.amount - SII.net_amount)` | DER, Q | Q-9 |
| IBT-097 / IBT-098 | Allowance reason / reason code | 0..1 | `cbc:AllowanceChargeReason` / `cbc:AllowanceChargeReasonCode` | Text `Discount`, code `95` (UNCL5189 "Discount") | DER | Code list `UNCL5189.gc` |
| IBT-095 / IBT-096 | Allowance VAT category / rate | 0..1 | `cac:TaxCategory/cbc:ID` / `cbc:Percent` | The category and rate of the lines it came from | DER | `aligned-ibrp-032` (category required), `ibr-115-ae` (not N), `ibr-168-ae` (E needs IBT-196) |
| IBT-093 / IBT-094 | Base amount / percentage | 0..1 | | Not emitted | - | `aligned-ibrp-057`, `ibr-131-ae`: both or neither, and they must reconcile exactly. Omitting both avoids rounding failures |
| IBG-21 | Document level charges | 0..n | `cac:AllowanceCharge[ChargeIndicator=true]` | Non-VAT rows in `SI.taxes` (freight, municipality surcharge, tourism levy; MoF-G 12.2 #7, #8) | Q | Each needs a VAT category. Q-10 |
| IBT-107 / IBT-108 | Sum of allowances / sum of charges | 0..1 | `LegalMonetaryTotal/cbc:AllowanceTotalAmount` / `cbc:ChargeTotalAmount` | Sum of the groups above | DER | `ibr-co-11`, `ibr-co-12` |

## 7. VAT breakdown

ERPNext has no tax category codes, so one has to be stored. Proposal: a CF `uae_vat_category` (S, Z, E, O, AE, N) and `uae_exemption_reason_code` (Aligned-TaxExemptionCodes) on **Item Tax Template**. Add a fallback `uae_default_vat_category` on **Sales Taxes and Charges Template** for lines without an item tax template.

Which rows of `SI.taxes` count as VAT is set per company in `Set` (a list of VAT account heads). Any other tax row is treated as a charge (section 6).

The line VAT amount comes from item-wise tax detail. **This differs between versions:**

- **v15**: `Sales Taxes and Charges.item_wise_tax_detail`, a JSON text field on each tax row.
- **v16**: that field is removed. The data lives in the child table `SI.item_wise_tax_details` (doctype `Item Wise Tax Detail`: `item_row`, `tax_row`, `rate`, `amount`, `taxable_amount`).

The compat layer exposes one `line_vat(si, row) -> (rate, amount)`.

| BT | Name | Card | MoF | UBL | Source | St | Notes |
|---|---|---|---|---|---|---|---|
| IBT-110 | Invoice total VAT amount | 1..1 | T32 C32 | `cac:TaxTotal/cbc:TaxAmount` (document currency) | Sum of VAT rows' `tax_amount_after_discount_amount` | DER | `ibr-co-14`: equals the sum of IBT-117 |
| IBT-111 | Total VAT in accounting currency | 0..1 | - | second `cac:TaxTotal/cbc:TaxAmount[@currencyID="AED"]` | The same rows' `base_tax_amount_after_discount_amount` | DER | `ibr-175-ae`: required when currency != AED |
| IBT-200 | Tax inclusive pricing | 0..1 | - | `cac:TaxTotal/cbc:TaxIncludedIndicator` | Always `false`; net amounts are emitted (Q-14) | CONST | All examples emit `false` |
| IBT-116 | VAT category taxable amount | 1..1 | T35 C35 | `cac:TaxSubtotal/cbc:TaxableAmount` | Per (category, rate): sum of line IBT-131 minus allowances plus charges in that group | DER | `aligned-ibrp-*-08` |
| IBT-117 | VAT category tax amount | 1..1 | T36 C36 | `cac:TaxSubtotal/cbc:TaxAmount` | Sum of `line_vat` amounts in the group | DER | `aligned-ibrp-s-09`: must equal taxable × rate within ±0.02. ERPNext rounds per line, so very long invoices can drift past 0.02. The pre-send validation will catch this |
| IBT-118 | VAT category code | 1..1 | T37 C37 | `cac:TaxSubtotal/cac:TaxCategory/cbc:ID` | Group key | DER | Latin `N`, see C-1 |
| IBT-119 | VAT category rate | 0..1 | T38 C38 | `.../cbc:Percent` | Group key | DER | Not emitted for E and O (`ibr-121-ae`, `aligned-ibrp-o-11-ae`). Z = 0. S must be exactly 5 (`ibr-190-ae`) |

PINT AE has no breakdown-level exemption reason (EN 16931's IBT-120/121 are not in the AE syntax binding). Exemption reasons are carried only at line level (IBT-185/186) and on document allowances and charges (IBT-196 to 199). `aligned-ibrp-s-10` forbids them on an S breakdown.

## 8. Document totals

| BT | Name | Card | MoF | UBL (`cac:LegalMonetaryTotal/`) | Source | St | Notes |
|---|---|---|---|---|---|---|---|
| IBT-106 | Sum of invoice line net amounts | 1..1 | T30 C30 | `cbc:LineExtensionAmount` | `SI.total` (= sum of `SII.amount`) | ERP | `ibr-co-10` |
| IBT-109 | Total without VAT | 1..1 | T31 C31 | `cbc:TaxExclusiveAmount` | IBT-106 - IBT-107 + IBT-108 (= `SI.net_total` + charges) | DER | `ibr-co-13` |
| IBT-112 | Total with VAT | 1..1 | T33 C33 | `cbc:TaxInclusiveAmount` | IBT-109 + IBT-110 | DER | `ibr-co-15` |
| IBT-113 | Paid amount | 0..1 | - | `cbc:PrepaidAmount` | POS: `SI.paid_amount`. Advances: Q-8 | DER, Q | |
| IBT-114 | Rounding amount | 0..1 | - | `cbc:PayableRoundingAmount` | `SI.rounding_adjustment` (0 when `disable_rounded_total`) | ERP | MoF-G 12.2 #5, #21: rounding happens at invoice level only |
| IBT-115 | Amount due for payment | 1..1 | T34 C34 | `cbc:PayableAmount` | IBT-112 - IBT-113 + IBT-114 | DER | `ibr-co-16` |

## 9. Lookups and predefined values

**Emirate codes** (`ibr-128-ae`). There is no code-list file for these; the values come from the rule text. If ERPNext's UAE regional setup is installed, `Address.emirate` holds the full name and maps like this:

| Abu Dhabi | Dubai | Sharjah | Umm Al Quwain | Fujairah | Ajman | Ras Al Khaimah |
|---|---|---|---|---|---|---|
| AUH | DXB | SHJ | UAQ | FUJ | AJM | RAK |

The regional field only exists when a company with country UAE was set up through ERPNext's regional hook. See Q-17.

**Predefined buyer endpoints** (scheme 0235), from MoF-G:

| Situation | Endpoint | Source |
|---|---|---|
| Domestic buyer not yet on e-invoicing | `9900000098` | MoF-G 10.2.2 |
| Export, buyer has no Peppol ID | `9900000099` | MoF-G 10.4 #8, 18.3.3 |
| Foreign buyer without a Peppol ID, not an export | `9900000098`; the buyer needs a tax number (`ibr-135-ae`) | MoF-G 18.2.2, 18.3.3 |
| Deemed supply | `9900000097` | MoF-G 10.4 #2 (but see C-4) |

**Units of measure** (IBT-130, UNECERec20). On v16, `UOM.common_code` exists, but ERPNext fills it from UN/CEFACT Rec 21 for packaging units. For example ERPNext ships `BX`, which is not in the PINT AE Rec 20 list; the list has `XBX`. On v15 the field does not exist.

**Decided:** our own CF `UOM.uae_unece_code` on v15 and v16. `common_code` is never read. On install, the field is seeded for ERPNext's standard UOM names from a mapping kept in the app (for example Box → `XBX`, Nos → `H87`). Every seeded value is checked against `UNECERec20.gc` by a test. Sending is blocked with an error naming the UOM if a line's UOM has no code.

## 10. Invoice lines

| BT | Name | Card | MoF | UBL (`cac:InvoiceLine` / `cac:CreditNoteLine`) | Source | St | Notes |
|---|---|---|---|---|---|---|---|
| IBT-126 | Line identifier | 1..1 | T39 C39 | `cbc:ID` | `SII.idx` | ERP | |
| IBT-129 | Invoiced quantity | 1..1 | T40 C40 | `cbc:InvoicedQuantity` / `cbc:CreditedQuantity` | `SII.qty` (`abs()` on returns) | ERP | |
| IBT-130 | Unit of measure code | 1..1 | T41 C41 | `.../@unitCode` | Section 9 | CF | |
| IBT-131 | Line net amount | 1..1 | T42 C42 | `cbc:LineExtensionAmount` | `SII.amount` (`abs()` on returns) | ERP | `ibr-147-ae`: must equal qty × (IBT-146 / IBT-149) to 2 dp |
| IBT-127 | Line note | 0..1 | - | `cbc:Note` | - | GAP | |
| IBG-26 | Line period | 0..1 | - | `cac:InvoicePeriod` | `SII.service_start_date` / `service_end_date` | ERP | Optional |
| IBT-153 | Item name | 1..1 | T50 C48 | `cac:Item/cbc:Name` | `SII.item_name` | ERP | |
| IBT-154 | Item description | 1..1 | T51 C49 | `cac:Item/cbc:Description` | `SII.description`, with HTML stripped | ERP | `ibr-125-ae` |
| IBT-155 | Seller's item identifier | 0..1 | - | `cac:Item/cac:SellersItemIdentification/cbc:ID` | `SII.item_code` | ERP | |
| IBT-157 | Item standard identifier (GTIN) | 0..1 | - | `cac:Item/cac:StandardItemIdentification/cbc:ID[@schemeID="0160"]` | `Item Barcode.barcode` whose `barcode_type` is a GTIN family type (EAN, EAN-8, EAN-13, GTIN, GTIN-14, UPC-A, UPC, JAN) | ERP | `ibr-174-ae`: **required on RCM lines** |
| BTAE-13 | Item type | 0..1 | - | `cac:Item/cac:CommodityClassification/cbc:CommodityCode` | CF `Item.uae_item_type` (G, S, B) | CF, Q | Setting it makes HS (G), SAC (S) or both (B) mandatory (`ibr-184/185/186-ae`). Q-11 |
| IBT-158 | Item classification (HS) | 0..n | - | `.../cbc:ItemClassificationCode[@listID="HS"]` | `Item.customs_tariff_number` | ERP | `ibr-188-ae`. MoF-G 12.2 #28: HS codes are optional for now |
| BTAE-17 | Service accounting code | 0..n | - | `cac:Item/cac:AdditionalItemIdentification/cbc:ID[@schemeID="SAC"]` | CF `Item.uae_sac_code` | CF, Q | `ibr-189-ae`. BTAE-17-2 (scheme version) is 1..1 and its value is not defined anywhere. Q-11 |
| BTAE-09 | Type of goods (RCM) | 0..1 | - | `.../cbc:NatureCode` | CF `Item.uae_rcm_goods_type` (GoodsType list) | CF | `ibr-166-ae`, `ibr-006-ae`: required on RCM lines |
| IBT-159 | Country of origin | 0..1 | - | `cac:Item/cac:OriginCountry/cbc:IdentificationCode` | `Item.country_of_origin` | ERP | Optional |
| BTAE-24 | Batch number | 0..1 | - | `cac:Item/cac:ItemInstance/cac:LotIdentification/cbc:LotNumberID` | `SII.batch_no` | ERP | Optional (MoF-G 12.2 #15) |
| IBT-151 | Line VAT category | 1..1 | T46 C46 | `cac:Item/cac:ClassifiedTaxCategory/cbc:ID` | Section 7 | CF | `ibr-145-ae`. `ibr-123-ae`: exactly one per line on 480/81 |
| IBT-152 | Line VAT rate | 0..1 | T47 C47 | `.../cbc:Percent` | `line_vat` rate | DER | Omitted for E and O. Required for AE (`aligned-ibrp-ae-05-ae`) |
| IBT-186 / IBT-185 | Line exemption reason code / text | 0..1 | - | `.../cbc:TaxExemptionReasonCode` / `cbc:TaxExemptionReason` | Item Tax Template CF | CF | `ibr-167-ae`: code required for E |
| IBT-146 | Item net price | 1..1 | T43 C43 | `cac:Price/cbc:PriceAmount` | `SII.rate` | ERP | `aligned-ibrp-004`: net = gross - discount |
| IBT-149 | Price base quantity | 1..1 | T45 C45 | `cac:Price/cbc:BaseQuantity` | `1` | CONST | `ibr-126-ae` |
| IBT-148 | Item gross price | 1..1 in group | T44 C44 | `cac:Price/cac:AllowanceCharge/cbc:BaseAmount` | `SII.price_list_rate` if it is >= `SII.rate`, otherwise `SII.rate` | DER | `ibr-126-ae`: always required, so the price allowance group is always emitted (as in the mandatory-fields example) |
| IBT-147 | Item price discount | 0..1 | - | `cac:Price/cac:AllowanceCharge/cbc:Amount` | IBT-148 - IBT-146 | DER | `ChargeIndicator` = false |
| BTAE-10 | Line amount payable in AED | 1..1 | T49 | `cac:ItemPriceExtension/cbc:Amount` | (`SII.base_amount` + line VAT in AED), net of its share of document allowances | DER, Q | `ibr-194-ae`: always required. In AED or in document currency: C-2, Q-5 |
| BTAE-08 | Line VAT amount in AED | 1..1 | T48 | `cac:ItemPriceExtension/cac:TaxTotal/cbc:TaxAmount` | `line_vat` amount × `SI.conversion_rate` | DER, Q | `ibr-104-ae`: required unless E. `ibr-163-ae`: **not allowed** for E. 0 for Z and AE (`ibr-165-ae`, `ibr-162-ae`) |
| IBG-27 / IBG-28 | Line allowances / charges | 0..n | - | `cac:AllowanceCharge` | Allowance: customer advances (Q-8). Other discounts go through the price group | DER | |

## 11. Credit-note specifics (ERPNext return Sales Invoice)

| BT | Name | Card | UBL | Source | St | Notes |
|---|---|---|---|---|---|---|
| IBT-003 | Credit note type code | 1..1 | `cbc:CreditNoteTypeCode` | 381 or 81 (section 1) | DER | |
| BTAE-03 | Credit note reason code | 1..1 | `cac:DiscrepancyResponse/cbc:ResponseCode` | CF `SI.uae_credit_reason` (CreditReason list: DL8.61.1.A to E, VD) | CF | `ibr-158-ae`, `ibr-001-ae`. Mandatory on every return before submit |
| IBG-03 | Preceding invoice | 0..n | `cac:BillingReference` | `SI.return_against` + its date | ERP | `ibr-055-ae`: required unless VD. ERPNext supports only one `return_against`. MoF-G 12.2 #3 allows several references (not supported in v1) |
| (all amounts) | | | | `abs()` of the ERPNext negative values | DER | A return with mixed-sign lines is rejected with a clear error |
| IBT-007 | VAT point date | must be absent | | | | `ibr-124-ae` |

Partial credit notes (MoF-G 12.2 #4) work naturally, because a return contains only the returned lines.

## 12. Inbound (PINT AE to draft Purchase Invoice)

The inbound direction uses the same table in reverse. Only the matching rules are new:

| PINT AE | Purchase Invoice | Rule |
|---|---|---|
| IBT-001, IBT-002 | `bill_no`, `bill_date` | Duplicate check on (supplier, `bill_no`) |
| IBT-034 / IBT-031 | `supplier` | Match on CF `Supplier.uae_peppol_endpoint`, then `Supplier.tax_id`. No match: create the log in status "Needs mapping"; do not create a Supplier |
| IBT-155 / IBT-157 / IBT-153 | `items[].item_code` | Match on supplier item code (`Item Supplier`), then GTIN barcode. No match: Settings fallback item, with the original name and description kept on the line |
| IBT-151 / IBT-152 | item tax template | Map the (category, rate) pair back to the company's Item Tax Template that carries the same CF category |
| 381 / 81 + IBG-03 | `is_return` + `return_against` | Look up the original by `bill_no` |

Inbound documents are validated with the same validators and stored on the log, whatever the result.

Found while implementing inbound:

- **ERPNext overrides the tax template.** ERPNext only allows an item the Item Tax Templates listed on the item or its group, and silently replaces any other with the first allowed one (`validate_item_tax_template`). A zero-rated purchase of an item set up as standard-rated therefore lands on the draft at 5%. Inbound does not fight this: it flags the line ("item X only allows template Y") together with the VAT difference. The fix is to add the zero-rated template to the item.
- **Matched by TRN, wrong endpoint.** A document whose buyer TRN is ours but whose endpoint is not is processed, and the mismatch is flagged.

## 13. Custom fields this implies

TRN is **not** listed as a new field: Company, Customer and Supplier already have the standard `tax_id` field on v15 and v16 (Q-1).

| Doctype | Fields |
|---|---|
| Company | `uae_tin`, `uae_legal_reg_id`, `uae_legal_reg_type`, `uae_legal_reg_authority`, `uae_passport_country` |
| Customer | `uae_einvoice_not_applicable`, `uae_peppol_endpoint`, `uae_peppol_scheme`, `uae_tin`, `uae_legal_reg_id`, `uae_legal_reg_type`, `uae_legal_reg_authority`, `uae_passport_country` |
| Supplier | `uae_peppol_endpoint`, `uae_peppol_scheme`, `uae_tin` (inbound matching) |
| Address | `uae_emirate` |
| Item | `uae_item_type`, `uae_sac_code`, `uae_rcm_goods_type` |
| Item Tax Template | `uae_vat_category`, `uae_exemption_reason_code`, `uae_exemption_reason` |
| Sales Taxes and Charges Template | `uae_default_vat_category` |
| UOM | `uae_unece_code` |
| Mode of Payment | `uae_payment_means_code` |
| Sales Invoice | 8 transaction-flag checks, `uae_einvoice_uuid` (RO, no_copy), `uae_einvoice_status` (RO), `uae_invoice_type_code` (RO), `uae_invoice_type_reason` (RO), `uae_invoice_type_override`, `uae_vat_point_date`, `uae_billing_frequency`, `uae_beneficiary_id`, `uae_principal_trn`, `uae_customs_ref`, `uae_credit_reason` |

---

## 14. Test scenarios

### Scenarios you listed

Each one has a matching reference example in the spec, which will become a golden-file starting point:

| Scenario | Spec reference |
|---|---|
| Standard rated | `Standard tax invoice.xml`, `Standard invoice Mandatory fields.xml` |
| Zero rated | `Zero rated supplies.xml` |
| Exempt | `Doc-level-*-E-category.xml` (lines with E plus exemption code) |
| Reverse charge | `Supply under Reverse charge mechanism.xml` |
| Foreign currency with AED conversion | `Exports.xml` (USD) |
| Discounts | `Doc-level-allowance-*.xml`, price discount in every example |
| Multi-line | `Standard.invoice.-.Extensive.xml` |
| Credit note referencing the original | `trn-creditnote/example/Standard tax credit Note.xml` |

### Scenarios the spec covers that are not on your list

All 21 are in the test plan. The **Phase** column is the build order you set: **v1** tests are implemented in step 3. **Later** tests exist from step 3 as skipped tests with a reason, so they show up in every test run.

| # | Scenario | Why it matters | Phase |
|---|---|---|---|
| 1 | **Commercial invoice (480) and commercial credit note (81)** | A different type code and different required fields (`ibr-136-ae`, `ibr-122-ae`). This covers exempt-only and out-of-scope invoices too | v1 |
| 2 | **Out of scope (category O)** | `aligned-ibrp-o-*` | v1 (part of the 480 cases) |
| 3 | **Exports**, including the predefined endpoint 9900000099 | Flag 8, delivery address `ibr-152-ae` | v1 |
| 4 | **Buyer not on e-invoicing** (predefined 9900000098) | `ibr-135-ae`. Very common during the 2026 to 2027 rollout | v1 |
| 5 | **Seller without TRN (TIN only)** | `Seller-TIN-identifier.xml`, `ibr-148-ae`, `ibr-177-ae` | Done (2026-12-29) |
| 6 | **Document-level charges** (surcharges, import VAT paid by an agent) | MoF-G 12.2 #7, #8 | Done (2026-12-29) |
| 7 | **Volume-discount credit note** (reason VD, no preceding invoice) | `Volume-discount-credit-note.xml`, `ibr-055-ae` | v1 |
| 8 | **Partial credit note** | MoF-G 12.2 #4 | v1 (part of credit notes) |
| 9 | **Rounding adjustment** and the 0.02 subtotal tolerance | MoF-G 12.2 #5, `ibr-co-16`, `aligned-ibrp-s-09` | v1 |
| 10 | **Advance payments / prepaid amount** | MoF-G 12.2 #9 versus Appendix 5 | Done (2026-12-29) |
| 11 | **Free zone** (flag 1, beneficiary) | `Supply involving free trade zone.xml`, `ibr-007-ae` | Done (2026-12-29) |
| 12 | **Deemed supply** (flag 2) | Predefined endpoint, no payment means or due date | Done (2026-12-29) |
| 13 | **Margin scheme** (flag 3, category N, VAT 0 displayed) | `ibr-116-ae`, `ibr-105-ae`, `ibr-108-ae`. ERPNext has no margin-scheme VAT logic | Later |
| 14 | **Summary invoice** (flag 4, invoicing period required) | `ibr-138-ae` | Done (2026-12-29) |
| 15 | **Continuous supply** (flag 5, billing frequency) | `Continuous.supplies.xml` | Done (2026-12-29) |
| 16 | **Disclosed agent billing** (flag 6, principal TRN) | `ibr-137-ae`, `ibr-176-ae`; credit-note example too | Done (2026-12-29) |
| 17 | **E-commerce** (flag 7, delivery address required) | `ibr-142-ae` | Done (2026-12-29) |
| 18 | **Combined scenarios** (several flags on one invoice) | MoF-G 10.4 closing note | Done (2026-12-29) |
| 19 | **Item type with HS / SAC codes** | `ibr-184-189-ae` | v1 for G + HS only. S/B wait for the SAC scheme version (Q-11) |
| 20 | **Buyer identified by passport or Emirates ID** | `Buyer-PAS-identifier.xml`, `ibr-010/011-ae` | Later |
| 21 | **Self-billing** | Out of scope | Not planned |

Cross-cutting tests in v1:

- Every code the mapper can emit (tax categories, type codes, units, payment means, credit reasons) is checked against the validator's own list, after the code lists are loaded and normalised to Latin characters (C-1).
- Reverse-charge lines without a GTIN are blocked, and the error names the item.
- A UOM without `uae_unece_code` is blocked, and the error names the UOM.

---

## 15. Problems found in the spec itself

| # | Problem | What I propose |
|---|---|---|
| C-1 | `Aligned-TaxCategoryCodes.gc` lists "Standard rate additional VAT" as **Greek capital Nu (U+039D)**, not Latin N. The Schematron (`ibr-139-ae`, `ibr-105-ae`, `ibr-116-ae`) and the `Margin scheme.xml` example use Latin `N`. | Decided: code lists are normalised to Latin characters when loaded; a test checks every emitted code against the validator's list. |
| C-2 | BTAE-10 and BTAE-08 are defined as "expressed in AED" (semantic model, MoF-M T48, T49, MoF-G 12.2 #16). In `Exports.xml` (USD invoice) both are given in **USD**: `currencyID="USD"`, 248750. No Schematron rule checks the currency. | Decided: AED (Q-5). Tracked in `spec_conflicts.md`. |
| C-3 | BTAE-20 is defined as "numeric with maximum 2 digits using a period as separator", but both USD examples contain `AED 913621.44`. | Follow the definition (Q-6). Tracked in `spec_conflicts.md`. |
| C-4 | MoF-G 10.4 #2 says a deemed supply buyer endpoint is **always** `0235:9900000097`. The example `Deemed.supply.-.predefined.endpoint.xml` uses a real buyer endpoint `1012345678`. | Follow MoF-G (Q-7). Tracked in `spec_conflicts.md`. |
| C-5 | MoF-M section 4.2 (commercial invoice) does not list BTAE-08 / BTAE-10, but `ibr-194-ae` requires BTAE-10 on every line, and `ibr-104-ae` requires both for any non-E line. | Follow the Schematron: emit them on 480/81 too. |
| C-6 | `ibr-187-ae` ("minimum number of digits should be 'X'") has the test `true()`, so it is a placeholder that never fires. | Ignore it; recheck on the next spec release. |
| C-7 | MoF-G 5.2 #7 says the ASP generates the UUID, but PINT AE makes BTAE-07 1..1 in the document we send. | Decided: we generate it (Q-2). Tracked in `spec_conflicts.md`. |
| C-8 | Some rule texts are broader than their tests. Example: `ibr-177-ae` says "either IBT-032 or IBT-031 must be provided", but the test only fires for agent billing. | Validate exactly as the Schematron does; build the mapping to satisfy the stricter text where it is cheap to do so. |
| C-9 | The guidelines V1.1 (01 June 2026) were published under a file name saying V1.0 / 23 Feb 2026. | Closed: V2.1 has its own URL. Recorded in VERSIONS.md. |
| C-10 | MoF-G 18.2.1 makes the type of a foreign buyer's legal registration number optional, but `ibr-180-ae` rejects a number without a type. | Follow the Schematron. Tracked in `spec_conflicts.md` 11. |

---

## 16. Decisions (2026-10-14)

| Q | Decision |
|---|---|
| Q-1 TRN | Reuse the standard `tax_id` on Company, Customer and Supplier. No new TRN fields. Validate the format per `ibr-132-ae` (15 digits, starts with 1, ends with 03). |
| Q-2 UUID | We generate a uuid4 once, when the invoice is first queued. It is stored on `SI.uae_einvoice_uuid` (read-only, no_copy) and reused on every retry, so resubmissions are idempotent. An adapter may map it to an ASP-specific ID. |
| Q-3 380 vs 480 | Automatic, with a read-only code and reason and a validated manual override. Rule in section 1. |
| Q-4 Transaction flags | Manual checkboxes on the Sales Invoice. "Export" is decided automatically and can be set by the user (Export / Not an Export): it applies when the buyer is outside the UAE, delivery is not to a UAE address and at least one line is zero rated. A credit note follows its original. Changed 2026-12-29 for MoF-G 18.2.2; before that, every non-UAE buyer was an export. No defaults from Customer. |
| Q-5 Line amounts | AED, converted with `SI.conversion_rate`, inside a single function (`to_aed()`) so it is easy to change. BTAE-10 includes VAT. Logged in `spec_conflicts.md`. |
| Q-6 BTAE-20 | Plain number with 2 decimals (`913621.44`), per the definition. |
| Q-7 Deemed supply | Endpoint `0235:9900000097`, per MoF-G. |
| Q-8 Advances | POS payments go into IBT-113. A customer advance has its own 380; the final invoice shows the balance as a line allowance (IBG-27) on the lines of the same VAT category, refers to the advance invoice (IBG-03) and leaves IBT-113 empty, per MoF-G Appendix 5. MoF-G 12.2 #9 still describes the older paid-amount method; the later, more detailed appendix is followed. A payment allocated without an advance invoice is blocked. |
| Q-9 Document discount | One allowance per VAT category and rate (section 6), for discounts on Net Total and on Grand Total: ERPNext lowers the net amounts in both cases. Cash or non-trade discounts do not lower the VAT and are blocked. |
| Q-10 Non-VAT tax rows | Each becomes a document-level charge (IBG-21). If a VAT row is calculated on it, it is split over the VAT categories of the items the way ERPNext spreads it; otherwise its row needs `uae_charge_vat_category` (Z or O). Reason codes: `FC` for freight, else `ABK`. |
| Q-11 Item type | BTAE-13 is emitted only when its required code is present. v1 emits `G` + HS from `Item.customs_tariff_number`. S and B wait until the SAC scheme version (BTAE-17-2) is known. |
| Q-12 Payment means | Default UNCL4461 code and company bank account per company in Settings. |
| Q-13 Debit notes | Out of scope; blocked with a message. |
| Q-14 Tax-inclusive prices | Net prices from `net_rate`; no price discount detail on those lines. |
| Q-15 Company currency | AED only; other companies get a settings error. |
| Q-16 Margin scheme | Later. |
| Q-17 Emirate | Own field `Address.uae_emirate` (AUH, DXB, ...), prefilled from the regional `emirate` field when it exists. A non-AE address with no state is **blocked** (no default was stated, so I chose not to invent a subdivision). |
| Q-18 Consumers | Explicit Customer flag `uae_einvoice_not_applicable`. |
| Q-19 RCM narrative | Generated into IBT-022 from the goods type. |

Other decisions from the review:

- **Reverse-charge GTIN.** A reverse-charge line with no GTIN (scheme 0160) blocks sending, and the error names the item. A GTIN is never made up.
- **VAT rounding.** VAT subtotals are built from line amounts and compared with ERPNext's VAT totals. If the difference exceeds 0.02, sending is blocked with an error showing both figures. The ERPNext setting that avoids this is documented in the user guide (step 4).

### Found while implementing step 3

These came out of running real ERPNext invoices through the full validator on v15 and v16:

- **Reverse charge VAT rate.** An AE line carries `Percent` 5 with zero VAT amounts, as in the spec's reverse-charge example. ERPNext charges 0% on such lines, so the 5 is the UAE standard rate, not a value read from the tax template.
- **Volume-discount credit notes carry no preceding invoice.** `ibr-055-ae` fails a VD credit note that has a `BillingReference`, although its message reads as if the reference were optional (spec_conflicts.md 7). The mapper drops it for VD.
- **Buyer legal ID needs a UAE type.** Under scheme 0235, a legal registration ID must have type TL, EID, PAS or CD (`ibr-180-ae`, `ibr-183-ae`). A customer's ID without a type (such as a foreign registration) is not sent. On 480/81, where it is mandatory, the invoice is blocked until both are set.
- **Rounding follows the site.** Amounts the mapper rounds itself use Frappe's `flt`, so the System Settings rounding method applies, as for ERPNext's own totals. A 3.125 VAT is 3.12 under banker's rounding.
- **ERPNext's built-in UAE tax templates.** The setup wizard creates one account per category (VAT 5%, VAT Zero, VAT Exempted). On a mixed invoice using the "UAE VAT 5%" sales template, a zero-rated item's account has no tax row, so ERPNext charges it 5%. Use one VAT account with Item Tax Templates that set 5% or 0% on it (documented in the user guide in step 4).
- **v15 setup wizard.** It creates UOMs with `db_insert`, which skips document hooks, so unit codes are also seeded from the `setup_wizard_complete` hook.
