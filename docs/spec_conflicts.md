# UAE e-invoicing: inconsistencies in the published specifications

This document lists places where the published UAE e-invoicing specifications disagree with each other or with their own reference material. For each one it gives the evidence on both sides and the interpretation our implementation uses until the point is clarified. We are raising these with our Accredited Service Provider and with the UAE Peppol Authority, and would welcome confirmation or correction.

## Documents referred to

| Short name | Document | Version |
|---|---|---|
| PINT AE | Peppol PINT AE Billing, https://docs.peppol.eu/poac/ae/pint-ae/ | 1.0.4 (release notes dated 2026-06-02, site built 2026-07-29) |
| MoF-M | UAE Electronic Invoice Mandatory Fields | V1.1, 28 October 2026 |
| MoF-G | UAE Electronic Invoicing Guidelines | V2.1, 25 November 2026 |

File paths below are relative to the PINT AE resources archive (`resources.zip`). Example files are under `trn-invoice/example/`.

---

## 1. Currency of the line amounts BTAE-10 and BTAE-08

**Question:** On an invoice in a currency other than AED, must "Invoice line amount in AED" (BTAE-10) and "VAT line amount in AED" (BTAE-08) be stated in AED, or in the invoice currency?

**Evidence for AED:**

- PINT AE semantic model, BTAE-10: "The total amount payable for each line item expressed in AED."
- PINT AE semantic model, BTAE-08: "The tax amount for each line item expressed in AED".
- PINT AE syntax binding, the group containing both: "LINE AMOUNTS IN ACCOUNTING CURRENCY (AED)".
- MoF-M section 4.1, rows 48 and 49: "VAT line amount in AED" and "Invoice line amount in AED".
- MoF-G section 12.2, item 16: "It is mandatory to specify the VAT amount and the total amount payable in AED for each service or goods supplied. [...] This requirement applies regardless of whether the invoice is issued in AED or any other currency."

**Evidence for the invoice currency:**

- Example `Exports.xml` (document currency USD, exchange rate 3.67285), lines 192 to 196:

  ```xml
  <cac:ItemPriceExtension>
      <cbc:Amount currencyID="USD">248750</cbc:Amount>  <!--  BTAE-10 -->
      <cac:TaxTotal>
          <cbc:TaxAmount currencyID="USD">0</cbc:TaxAmount>   <!--  BTAE-08 -->
  ```

  The same pattern appears in `Exports.-.predefined.endpoint.xml`.

- No Schematron rule checks the currency of these two elements, so both forms pass validation.

**Our interpretation:** AED, converted at the invoice exchange rate (BTAE-04). We follow the normative definitions and the Ministry's mandatory fields list over the example. BTAE-10 includes VAT, as in `Standard invoice Mandatory fields.xml` (line net 1000 + VAT 50 = BTAE-10 1050).

**Request:** Confirm AED, and correct the two export examples if so.

---

## 2. Format of BTAE-20 (invoice total with VAT in AED)

**Evidence for a plain number:** PINT AE semantic model, BTAE-20: "Given in AED as numeric with maximum 2 digits using a period as separator."

**Evidence for a prefixed value:** `Exports.xml` and `Exports.-.predefined.endpoint.xml`, line 46:

```xml
<cbc:DocumentDescription>AED 913621.44</cbc:DocumentDescription> <!--  BTAE-20 -->
```

No Schematron rule checks the format; `ibr-175-ae` only checks that the element exists.

**Our interpretation:** a plain number with two decimals, for example `913621.44`, per the definition.

**Request:** Confirm the format that the receiving side and the FTA reporting expect.

---

## 3. Buyer endpoint for deemed supplies

**Evidence for a fixed endpoint:** MoF-G section 10.4, scenario 2 (Deemed supply): "In the case of a deemed supply, the buyer electronic address should always be 0235: 9900000097. This value does not change based on the identity of the supplier."

**Evidence for the real buyer endpoint:** example `Deemed.supply.-.predefined.endpoint.xml`. Despite its name, line 77 has the buyer endpoint `<cbc:EndpointID schemeID="0235">1012345678</cbc:EndpointID>` rather than `9900000097`.

**Our interpretation:** `0235:9900000097`, per MoF-G.

**Request:** Confirm, and correct the example if so.

---

## 4. Character used for tax category "Standard rate additional VAT"

**Code list:** `trn-invoice/codelist/Aligned-TaxCategoryCodes.gc` (and the credit-note copy), line 82: the code is `Ν`, which is **GREEK CAPITAL LETTER NU (U+039D)**, not LATIN CAPITAL LETTER N (U+004E). The published code-list web page shows the same Greek character.

**Validator and examples:** `PINT-jurisdiction-aligned-rules.sch` rules `ibr-139-ae`, `ibr-105-ae` and `ibr-116-ae`, and the example `Margin scheme.xml`, all use Latin `N`. `ibr-139-ae` accepts only `' S E O AE Z N '` (Latin). An implementation that reads the tax category list from the genericode file therefore produces documents that fail validation.

**Our interpretation:** Latin `N`. We normalise the code lists to Latin characters when loading them.

**Request:** Correct the genericode file.

---

## 5. Who generates the invoice UUID (BTAE-07)

**Evidence that the ASP generates it:** MoF-G section 5.2, table row 7: "Generating a UUID for every Electronic Invoice to ensure that each Electronic Invoice is uniquely identified and prevent duplication of the same Electronic Invoice": Supplier **N**, Buyer **N**, ASP **Y**. The glossary also says the UUID is "generated by an algorithm in the Electronic Invoicing System".

**Evidence that it must already be in the document:** PINT AE BTAE-07 "Unique Identifier Number" has cardinality 1..1, and `ibr-193-ae` ("The unique identifier number (BTAE-07) must be provided") is fatal.

**Our interpretation:** the supplier's system generates a UUID version 4 when the invoice is first queued for sending. It stays the same on every retry, so a resubmission can be recognised as a duplicate. An ASP that issues its own identifier can map ours to theirs.

**Request:** Confirm whether an ASP may (or must) replace a UUID supplied by the issuer.

---

## 6. Mandatory fields for a commercial invoice versus the validator

**MoF-M section 4.2** (Commercial Electronic Invoice) does not list "VAT line amount in AED" or "Invoice line amount in AED". They appear only in section 4.1 (Tax Invoice).

**Validator:** `ibr-194-ae` ("Invoice line Amount payable (BTAE-10) must be provided") applies to every invoice and credit note line regardless of type code. `ibr-104-ae` requires both BTAE-10 and BTAE-08 on every line whose category is not E.

**Our interpretation:** emit both on commercial invoices (type 480) and commercial credit notes (type 81) too, following the validator.

**Request:** Align MoF-M section 4.2 with the validator, or relax the rules for 480/81.

---

## 7. Rules whose test does not match their message

| Rule | Message | Test | Effect |
|---|---|---|---|
| `ibr-187-ae` | "The minimum number of digits to be provided should be 'X' in Item classification identifier (ibt-158) and Service accounting code (BTAE-17)." | `true()` | Never fires. The minimum length is not defined anywhere. |
| `ibr-177-ae` | "Either Seller tax registration identifier (IBT-032) or Seller VAT identifier (IBT-031) MUST be provided" | Fires only when transaction type position 6 (disclosed agent billing) is 1 | The message reads as a general requirement, but it is enforced only for agent billing. |
| `ibr-055-ae` | "Preceding invoice reference (IBG-03) is must when invoice type code (IBT-003) is 381 or 81 except when the [BTAE-03] Credit note reason code is 'VD'." | Passes only if a VD credit note has **no** `cac:BillingReference` | The message suggests the reference is optional for VD; the test forbids it. The official VD example has none, so the test is likely the intent. |
| `ibr-128-ae` | The country subdivision of the seller (IBT-039), buyer (IBT-054) and others must be an emirate code when the country is AE. | Not run on the seller's and buyer's address: another rule for the same element comes first, and a Schematron pattern applies only the first match | "Dubai" instead of "DXB" passes validation. The app fills in the code itself; the website in `checker/` reports it separately. |
| `aligned-ibrp-s-08` and others that compare amounts | The amounts must match. | Stops with an XPath error when `cbc:TaxableAmount` is absent | No report at all. The app records that the rules could not finish and treats the document as invalid. |

**Our interpretation:** validate exactly as the Schematron tests do. Where the message is stricter and it is cheap to comply (as with `ibr-177-ae`), our documents satisfy the message as well.

**Request:** Run `ibr-128-ae` on every address, make the amount rules cope with an absent amount, state the intended minimum length for `ibr-187-ae`, confirm the scope of `ibr-177-ae`, and confirm that a VD credit note must not reference an invoice (`ibr-055-ae`).

---

## 8. Service accounting code scheme version (BTAE-17-2)

BTAE-17-2 "Service Accounting code Scheme version identifier" has cardinality 1..1 whenever a service accounting code (BTAE-17) is given, and `ibr-189-ae` fixes the scheme identifier to `SAC`. None of the published documents gives the value to use for the scheme version, or the SAC code list itself.

**Our interpretation:** we do not emit service accounting codes (and therefore item type `S` or `B`) until this is published.

**Request:** Publish the SAC code list and its version identifier.

---

## 9. Guidelines file version

The document served at
`https://mof.gov.ae/wp-content/uploads/2026/02/UAE-Electronic-Invoicing-Guidelines_V-1.0-23Feb2026.pdf`
(downloaded 2026-10-14, SHA-256 `f84f452ae1fe9db6cf7af9bb894e5652c72f08fff44018208f9e9874f5b061bf`) states on its cover "Version V 1.1, Date: 01 June 2026". The file name and URL still say V1.0 / 23 Feb 2026, which makes it hard to tell which version a reader has.

**Request:** Publish each version under its own file name, or keep a version history on the e-invoicing page.

---

## 10. Official example that fails the UBL 2.1 schema

`trn-creditnote/example/Volume-discount-credit-note.xml` does not validate against `UBL-CreditNote-2.1.xsd`. Inside `cac:CreditNoteLine`, lines 181 to 190 place `cac:DiscrepancyResponse` before `cac:OrderLineReference`:

```xml
	<cac:DiscrepancyResponse>
		<cbc:ResponseCode>VD</cbc:ResponseCode>
		<cbc:Description>Volume discount</cbc:Description>
	</cac:DiscrepancyResponse>
		<cac:OrderLineReference>
```

The schema sequence for `CreditNoteLineType` is `... InvoicePeriod, OrderLineReference, DiscrepancyResponse, DespatchLineReference ...`, so the schema validator reports: "Element OrderLineReference: This element is not expected." All 29 other 1.0.4 examples pass both the schema and the two Schematrons.

**Our interpretation:** the schema is authoritative. Our volume-discount credit notes follow the schema order. We test against a corrected copy of this example.

**Request:** Correct the element order in the example.

---

## 11. Legal registration number of a foreign buyer

**Evidence that the type is optional:** MoF-G sections 18.2.1 and 18.2.2: for a buyer outside the UAE any valid registration number from its own country may be given (IBT-047), and the type of that number (BTAE-16) is optional.

**Evidence that it is required:** `ibr-180-ae` is fatal when a buyer with an endpoint under scheme `0235` has a legal registration number without one of the UAE types (`TL`, `EID`, `PAS`, `CD`). It does not look at the buyer's country, and a foreign buyer without a Peppol ID always has a predefined `0235` endpoint.

**Our interpretation:** follow the validator. A number without a type is not sent. On commercial invoices (480/81), where the number is mandatory (`ibr-136-ae`), the user must choose a type.

**Request:** Limit `ibr-180-ae` to buyers in the UAE, or state which type a foreign company registration number should use.

---

## 12. VAT rate of a document-level discount on reverse-charge items

**Evidence for zero:** `aligned-ibrp-ae-06` (and `ae-07` for charges) in PINT AE 1.0.4: the rate of a document-level allowance in category AE must be zero.

**Evidence against zero:** the same rule in the version A-Cube's sandbox runs (seen on 2026-12-29) says the rate must be greater than zero, and refuses the document with HTTP 422.

**Our interpretation:** no value passes both, so a discount on the invoice total is stated on the reverse-charge lines themselves (IBT-136), which carry no rate of their own.

**Request:** Confirm the rate, and which version of the rules the ASPs must run.
