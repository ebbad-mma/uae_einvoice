# UAE E-Invoice: user guide

This guide is for the people who set up and use UAE e-invoicing in ERPNext: the system administrator or implementer who configures it, and the finance team who sends and receives e-invoices.

The app sends your Sales Invoices and credit notes as UAE e-invoices (PINT AE format) through your Accredited Service Provider (ASP), and turns e-invoices your suppliers send you into draft Purchase Invoices. It works on ERPNext v15 and v16.

Contents:

1. [Before you start](#1-before-you-start)
2. [Set up your company](#2-set-up-your-company)
3. [Set up VAT correctly](#3-set-up-vat-correctly)
4. [Set up items, units and payment methods](#4-set-up-items-units-and-payment-methods)
5. [Set up customers and suppliers](#5-set-up-customers-and-suppliers)
6. [Connect to your ASP](#6-connect-to-your-asp)
7. [Sending e-invoices](#7-sending-e-invoices)
8. [Credit notes](#8-credit-notes)
9. [Receiving e-invoices](#9-receiving-e-invoices)
10. [Printing an e-invoice](#10-printing-an-e-invoice)
11. [Error messages and what to do](#11-error-messages-and-what-to-do)
12. [Customer advances](#12-customer-advances)
13. [Freight, charges and discounts](#13-freight-charges-and-discounts)
14. [Special transaction types](#14-special-transaction-types)
15. [Check that you are ready](#15-check-that-you-are-ready)
16. [What is not supported yet](#16-what-is-not-supported-yet)

---

## 1. Before you start

You need:

- **A contract with an Accredited Service Provider (ASP)**, and your onboarding with that ASP completed through EmaraTax. The ASP gives you your Peppol participant identifier: `0235` followed by your 10-digit TIN.
- **Your TRN and TIN.** Your TIN is the first 10 digits of your TRN. If you are not registered for VAT, you have a TIN only.
- **Your trade licence number** and the name of the authority that issued it (for example "Dubai Economy and Tourism").
- **Your company's default currency set to AED.** Only AED companies are supported.
- **The ERPNext scheduler and background workers running.** E-invoices are sent in the background. Without the scheduler, nothing is retried, polled or received. Your system administrator can check with `bench --site <your site> scheduler status` and turn it on with `bench --site <your site> enable-scheduler`.

Who can do what:

| Role | Can |
|---|---|
| Accounts Manager, E-Invoice Manager, System Manager | Change the e-invoice settings, resend failed e-invoices, reprocess received ones |
| Accounts User | See e-invoice status, view and print e-invoices |

Give the **E-Invoice Manager** role to someone who should manage e-invoicing without being an Accounts Manager.

---

Everything is on the **UAE E-Invoice** page in the menu: settings, the readiness report and the list of e-invoices. The steps in short:

1. Company details and address (section 2).
2. **Set Up VAT** in the settings, then a tax template on each item (section 3).
3. Add your company to the settings and connect your ASP (section 6). For payment by credit transfer you need a **Bank Account**; only a System Manager can create the **Bank** it belongs to.
4. Open **UAE E-Invoice Readiness** and work through what it lists (section 15).

---

## 2. Set up your company

Open your **Company** and fill in:

| Field | What to enter |
|---|---|
| Tax ID | Your 15-digit **TRN** (starts with 1, ends with 03). ERPNext's own Tax ID field is used; there is no separate TRN field. |
| UAE TIN | Leave empty if you have a TRN: the first 10 digits are used. Fill it in if you are not registered for VAT (then leave Tax ID empty; never enter a Corporate Tax number there), or if you belong to a VAT group and have your own TIN. |
| Legal Registration Type | Usually **TL** (trade licence). Also EID (Emirates ID), PAS (passport) or CD (Cabinet Decision). |
| Legal Registration Number | Your trade licence number. |
| Licence Issuing Authority | Required for a trade licence, for example "Dubai Economy and Tourism". |

Then open your company's **Address** (the one set as your company address) and select the **Emirate**. Address Line 1 and City are required too.

---

## 3. Set up VAT correctly

This is the step that matters most. Every e-invoice line must carry a UAE VAT category, and the VAT ERPNext calculates must match it.

### 3.1 Use one VAT account

**The quick way:** open **UAE E-Invoice Settings** and click **Set Up VAT**. Choose the company and the account your 5% sales VAT is posted to. The app creates the templates below, a sales tax template for them, and adds the account to the VAT accounts (3.2). Templates you already have are not changed, and one that already fits is reused. Then choose the right template on each item.

To do it by hand, or to check the result:

Use **one** output VAT account (for example "VAT 5%"), with **Item Tax Templates** that set the rate on that same account:

| Item Tax Template | UAE VAT Category | Rate on your VAT account |
|---|---|---|
| Standard rated | S | 5% |
| Zero rated | Z | 0% |
| Exempt | E (and choose a **VAT Exemption Reason**) | 0% |
| Out of scope | O | 0% |
| Reverse charge | AE | 0% |

Set the **UAE VAT Category** on each Item Tax Template, and the **Default UAE VAT Category** on your Sales Taxes and Charges Template (used for lines without an item tax template, usually S).

> **Warning: ERPNext's built-in UAE templates.** When you create a UAE company, ERPNext creates separate accounts for each category ("VAT 5%", "VAT Zero", "VAT Exempted") and a template for each. If an invoice is created through **Data Import or the API** with the "UAE VAT 5%" tax template, a zero-rated or exempt item is **charged 5%**: its Item Tax Template only sets a rate on "VAT Zero", so the item falls back to the 5% row. (In the normal screen flow ERPNext adds the extra tax row and the result is correct.) The app blocks such an invoice from being sent, naming the item and the tax row, but it is better to set up one VAT account as shown above.

### 3.2 Tell the app which accounts are VAT

In **UAE E-Invoice Settings > VAT Accounts**, add your VAT account(s) for each company. Any other row in an invoice's taxes table (freight, for example) is treated as a charge (section 13).

### 3.3 Leave row-wise tax rounding off

In **Accounts Settings**, keep **Round Tax Amount Row-wise** unticked (the ERPNext default). When it is on, ERPNext rounds the VAT of every line separately; on an invoice with many small lines the total can drift from "taxable amount x 5%" by more than the 0.02 the UAE rules allow, and the e-invoice is blocked. For example, ten lines of 0.30 give 0.20 VAT instead of 0.15. The settings page warns you if this option is on.

### 3.4 How the invoice type is chosen

The app chooses the e-invoice type automatically and shows it, with the reason, on the invoice's **UAE E-Invoice** tab:

| Type | Name | When |
|---|---|---|
| 380 | Tax Invoice | Your company has a TRN and at least one line is standard rated, zero rated or reverse charge |
| 480 | Commercial Invoice | Every line is exempt or out of scope, or your company has no TRN and charges no VAT |
| 381 | Tax Credit Note | A return against a 380 |
| 81 | Credit Note | A return against a 480 |

A company that is not registered for VAT cannot charge VAT or issue a tax invoice. If one of its lines is standard rated or reverse charge, the e-invoice is blocked and the error names the row. Such a company does not need a VAT account in the settings.

You can set **Override E-Invoice Type**, but the e-invoice is still checked against the UAE rules before it is sent.

---

## 4. Set up items, units and payment methods

### Units of measure

Every unit used on an invoice needs a **UN/ECE Unit Code** (on the UOM). The standard ERPNext units are filled in automatically, for example Nos = `H87` (piece), Kg = `KGM`, Box = `XBX`. For any unit you created yourself, open the UOM and enter its code from UN/ECE Recommendation 20. An invoice with a unit that has no code is not sent, and the error names the unit.

### Items

| Field | When it is needed |
|---|---|
| Item Tax Template (Taxes table on the item) | Always, to give each line its VAT category (section 3) |
| Barcodes: a GTIN (barcode type EAN, EAN-13, EAN-8, GTIN, GTIN-14, UPC, UPC-A or JAN) | **Required for reverse-charge items.** Without it the invoice is not sent, and the error names the item. The app never invents one. |
| Reverse Charge Goods Type | Required for reverse-charge items: electronic devices, gold and diamonds, crude or refined oil, natural gas, pure hydrocarbons |
| Customs Tariff Number (HS code) | Optional for now. If you set **E-Invoice Item Type** to G (goods), the HS code is sent with it. |

If you **buy** an item at a different VAT category than you sell it (for example you buy it zero rated), add that Item Tax Template to the item's Taxes table as well. ERPNext only lets an item use the templates listed on it (section 9).

### Payment methods

On each **Mode of Payment** you use, set the **UAE Payment Means Code**: 1 instrument not defined, 10 cash, 20 cheque, 21 banker's draft, 30 credit transfer, 49 direct debit, 54 credit card, 55 debit card, 68 online payment service. For invoices on credit, the company's default (section 6) is used.

---

## 5. Set up customers and suppliers

### Customers

| Field | What to enter |
|---|---|
| Tax ID | The customer's 15-digit TRN, if they have one. Foreign VAT numbers are fine. |
| Peppol Endpoint ID | The customer's participant ID without the scheme (usually their 10-digit TIN). **Leave it empty if they are not on e-invoicing yet**: the app then uses the UAE's predefined address for them. You still need to send such customers a normal PDF tax invoice as well. |
| Legal Registration Type and Number | Their trade licence (TL) or other UAE registration. **Required for commercial invoices (480).** A foreign registration without a UAE type is not sent. |
| E-Invoicing Not Applicable | Tick for consumers who are not in business. Their invoices are not e-invoiced. |

Each customer's billing **Address** needs Address Line 1, City and, for the UAE, the **Emirate**. For a foreign address, fill in State/Province.

### Suppliers

For received e-invoices to find the supplier, set the supplier's **Tax ID** (TRN) or their **Peppol Endpoint ID**. Suppliers are never created automatically.

---

## 6. Connect to your ASP

Open **UAE E-Invoice Settings**:

| Section | Field | What to enter |
|---|---|---|
| (top) | ASP Adapter | The adapter for your ASP. **Mock** only simulates an ASP, for testing. |
| | Environment | Sandbox while testing with your ASP, Production when live. |
| ASP Connection | Base URL, Client ID, Username, Client Secret, API Key, Password | As given by your ASP. Secrets are stored encrypted and never shown or logged. Never put credentials in Adapter Options. |
| Retry Policy | Max Retries, First Retry After, Backoff Factor, Max Delay | How the app retries when the ASP is unreachable. The defaults (5 retries, starting after 5 minutes, doubling, at most 6 hours apart) suit most companies. |
| Inbound | Pull Inbound E-Invoices | Tick to receive e-invoices (section 9). |
| | Fallback Item for Unmatched Lines | An item (for example "Unmatched purchase") used when a supplier's line cannot be matched. |
| Companies | Company, Enabled | Each company that sends e-invoices. |
| | Default Payment Means | For credit sales, usually 30 (credit transfer). |
| | Payee Bank Account | Required with 30; its IBAN is sent so your customer can pay you. |
| | Purchase Taxes Template | Applied to drafts created from received e-invoices. |
| VAT Accounts | Company, VAT Account | See section 3.2. |

### 6.1 A-Cube

| Field | What to enter |
|---|---|
| ASP Adapter | A-Cube |
| Environment | Sandbox or Production. The address follows from it, so leave **Base URL** empty. |
| Username, Password | The email and password of your A-Cube account. |
| Webhook Token | Only if you use webhooks: a long random text (at least 20 characters). |

Each company must first be onboarded as a legal entity in the same A-Cube environment, with the TIN your invoices are sent from.

**Webhooks (optional).** Without them the app asks A-Cube for changes every 5 minutes. With them it asks as soon as A-Cube reports a change. Your site must be reachable over public HTTPS. In the A-Cube dashboard, create one webhook for each of these events: `invoice.outbound`, `credit_note.outbound`, `invoice.inbound` and `credit_note.inbound`, with:

- Target: `https://<your site>/api/method/uae_einvoice.asp.acube_webhook.receive`
- Authentication type: header
- Key: `X-ACube-Token` (do not leave it empty: A-Cube's default key does not work with ERPNext)
- Token: the same text as **Webhook Token** in the settings

An e-invoice becomes **Accepted** only when the customer's provider has accepted it **and** A-Cube has reported it to the FTA. Until both are done it stays **Submitted**. A-Cube reports no change when only the tax report is finished, so even with webhooks an accepted e-invoice can stay **Submitted** for up to 5 minutes more. Received e-invoices are looked up for the last 30 days; to go further back, set `{"inbound_lookback_days": 90}` in Adapter Options.

### 6.2 Switch it on

Finally tick **Enabled** and save. From now on, submitting a Sales Invoice of an enabled company sends it.

---

## 7. Sending e-invoices

Submit the Sales Invoice as usual. When you click Submit, the app first checks the e-invoice. If it would fail, it lists what is wrong and you choose: **Go Back** to fix it, or **Submit Anyway**. This matters because most fields are locked after submitting. Nothing is blocked; the e-invoice is then prepared and sent in the background a moment later. A banner at the top of the invoice shows its progress, and updates by itself.

| Status | Meaning | What to do |
|---|---|---|
| Queued | Waiting to be sent, or waiting to retry after the ASP could not be reached ("retry 2 at ...") | Nothing; it retries by itself |
| Validated | The e-invoice was built and passed all UAE checks | Nothing |
| Submitted | Handed to your ASP; waiting for its confirmation | Nothing, unless the banner says the customer could not be reached: then check the customer's TIN and ask them whether they are registered. Do not send it again; the ASP keeps trying |
| Accepted | Delivered to your customer's ASP and reported to the FTA | Done |
| Rejected | Your ASP or the customer's ASP rejected it; the reason is shown | Fix the cause (see the message), then **Resend** |
| Failed | It could not be sent: a problem in the invoice data, a setup problem, or the ASP refused your credentials | Read the message, fix the data or setup, then **Resend** |
| Not Applicable | E-invoicing does not apply (for example a consumer customer) | Nothing |

The **E-Invoice** button group on the invoice has:

- **Print e-invoice**: the readable e-invoice (section 10).
- **View e-invoice XML**: the exact XML, with the validation result, and a download button.
- **Resend**: for Failed or Rejected e-invoices. The e-invoice keeps the same identifier (UUID), so the ASP recognises it as the same document.
- **Send e-invoice**: for invoices submitted before e-invoicing was enabled.
- **Open Log**: the full history.

Every e-invoice has a log under **UAE E-Invoice Log**. Use the filters for status, direction, company and document type, for example to list everything that failed this week.

**Export invoices.** An invoice is marked as an export when the customer's address is outside the UAE, the delivery address is not in the UAE, and at least one line is zero rated. The reason is shown next to the e-invoice type. If that is wrong for a sale, tick **Export** or **Not an Export** on the invoice's **UAE E-Invoice** tab before submitting. A credit note follows its original invoice. Ask your tax adviser if you are not sure that a sale qualifies.

A customer outside the UAE needs a tax number in **Tax ID** when the sale is not an export and they have no Peppol Endpoint ID. For exports, the customer's address is sent as the delivery address, and amounts in a foreign currency are also stated in AED at the invoice's exchange rate.

---

## 8. Credit notes

Make a return from the original Sales Invoice as usual (Create > Return / Credit Note). On the return's **UAE E-Invoice** tab, choose the **Credit Note Reason**:

| Code | Reason |
|---|---|
| DL8.61.1.A | The supply was cancelled |
| DL8.61.1.B | The tax treatment changed because the nature of the supply changed |
| DL8.61.1.C | The agreed price changed (for example bad debt relief) |
| DL8.61.1.D | Goods or services were returned |
| DL8.61.1.E | VAT was charged or applied in error |
| VD | Volume discount |

A partial return (only some lines or quantities) is fine. A volume-discount (VD) credit note is sent without a reference to the original invoice, as the UAE rules require.

Debit notes are not supported: the UAE e-invoice format has no debit note. Issue an additional invoice instead.

---

## 9. Receiving e-invoices

When **Pull Inbound E-Invoices** is ticked, the app collects e-invoices from your ASP every 5 minutes. Each one is stored with its original XML before the ASP is told it arrived, so none is lost.

For each received e-invoice the app creates a **draft** Purchase Invoice. **It never submits one**: someone always reviews and submits it.

How it is matched:

| What | Matched by | If it cannot be matched |
|---|---|---|
| Your company | Your Peppol address, then your TRN | No draft; listed as Needs Review |
| Supplier | Their Peppol address, then their TRN | No draft. Create or fix the supplier, then click **Reprocess** on the log. |
| Item | Your Supplier Part Number for that supplier (Item > Supplier Items), then the GTIN barcode | The Fallback Item is used, with the supplier's own description, and it is flagged. Without a Fallback Item, no draft is made. |
| Unit | UN/ECE Unit Code | The item's default unit is used, and it is flagged |
| VAT | An Item Tax Template with the same UAE VAT category | Flagged |
| Totals | Compared with the e-invoice | Flagged if they differ |
| Duplicate | Same supplier and supplier invoice number | No second draft; flagged |
| Credit note | The original Purchase Invoice by supplier invoice number | A draft return; flagged if the original is not found |

Everything that could not be matched is listed in **E-Invoice Review Notes** on the draft (with an orange banner) and on the log. A log with status **Draft Created** matched everything; **Needs Review** means someone must check it.

> **About VAT on received invoices.** ERPNext only lets an item use the Item Tax Templates listed on that item. If a supplier invoices an item as zero rated but your item only has the standard-rated template, ERPNext uses the standard template and the draft charges 5%. The draft is flagged ("item X only allows template Y" and "VAT differs"). Add the zero-rated template to the item, or correct the draft before submitting.

The due date is the one on the e-invoice, even if the supplier has other payment terms in ERPNext.

ERPNext usually keeps two decimals in a price, while suppliers may use more. The rounding then goes into the draft's **Additional Discount**, so that the total before VAT equals the e-invoice; a comment on the draft shows the amount.

To start over, delete the draft and click **Reprocess** on the log: a new draft is made from the same e-invoice.

To compare a draft with what the supplier actually sent, use **Print received e-invoice** on the draft.

---

## 10. Printing an e-invoice

**Print e-invoice** (on the Sales Invoice) and **Print received e-invoice** (on a draft from a received e-invoice) open a readable version of the e-invoice. You can also open any **UAE E-Invoice Log** and print it with the **UAE E-Invoice** print format.

It is built from the stored XML, so it shows exactly what was sent or received, even if the ERPNext document changed later. Use it to:

- check what a supplier actually invoiced against the draft Purchase Invoice;
- answer a customer's question about what you sent;
- provide records to the FTA in readable form (MoF guidelines 5.4).

It is not a replacement for the normal invoice print: customers who are not on e-invoicing yet still need your regular PDF tax invoice.

---

## 11. Error messages and what to do

The app checks every e-invoice before sending and lists every problem at once. The most common ones:

| Message (shortened) | What to do |
|---|---|
| UOM X has no UN/ECE Unit Code | Open the UOM and enter its code (section 4) |
| Row N: reverse-charge item X has no GTIN barcode | Add the item's GTIN on its Barcodes table (section 4) |
| Row N (X) is zero rated / exempt / out of scope but is charged VAT by tax row M | Fix the tax setup (section 3.1), then make a new invoice |
| Row N (X) is standard rated but is charged R% instead of 5% | Fix the tax rate in the template |
| VAT for 5% lines is A, but B x 5% = C | Usually Round Tax Amount Row-wise is on (section 3.3) |
| Row N: no UAE VAT category | Set the UAE VAT Category on the Item Tax Template or the taxes template |
| Customer X: Legal Registration Type and Number are required on commercial invoices | Fill them in on the customer |
| Customer address: select the Emirate | Edit the address |
| Tax row N: no VAT is charged on this charge | Calculate VAT on it, or choose its VAT category (section 13). If the row is VAT, add its account to VAT Accounts |
| ERPNext's own total does not add up | Set Apply Additional Discount On to Net Total. It happens when a discount on the Grand Total is combined with a fixed charge |
| A payment cannot be allocated as an advance here | Make an advance invoice and deduct it (section 12) |
| Advance invoice X has N left to deduct | It was already used; lower the amount |
| A Billing Frequency needs the invoicing period | Fill in From Date and To Date |
| The generated XML failed validation: rule-id | Contact support with the log number; the rule is listed in the log's Validation Report |
| ASPAuthError | Check the credentials in Settings, then Resend |
| Gave up after N attempts | The ASP was unreachable for too long. Check your connection or the ASP's status, then Resend |

After fixing data on a submitted invoice's master records (customer, item, UOM), use **Resend**. If the invoice itself is wrong:

- **Failed or Rejected:** cancel it, amend it and submit the corrected invoice. The amended invoice is sent as a new e-invoice. The app refuses to cancel in two cases: your customer already received the invoice and only the report to the FTA failed (**Delivered to Buyer** is ticked on the log), or an attempt to send it got no answer and your ASP turns out to have it. Click **Resend** to update the status, then create a credit note.
- **Submitted or Accepted:** it is already with your customer and the tax authority, so the app does not let you cancel it. Create a credit note instead.
- **Still Queued:** you can cancel it, and it will not be sent.

### Moving from the sandbox to production

After you change Environment to Production, nothing you sent to the sandbox counts as issued. Invoices still waiting from the sandbox are not sent on their own; they show as Failed. Open each real invoice that has to be issued and click **Resend**. Invoices sent only to the sandbox can still be cancelled.

Opening invoices (**Is Opening Entry** = Yes) are never sent, because the previous system already issued them.

---

## 12. Customer advances

When a customer pays in advance, UAE rules want a tax invoice for the advance. The final invoice then covers only the balance and refers to the advance invoice.

**Set up once:** in **UAE E-Invoice Settings**, click **Set Up Customer Advances**. It creates an "Advance Payment" item and a "Customer Advances" liability account for each company. It also lets ERPNext accept negative rates, because the deduction needs one; the app keeps refusing negative rates on every other line of Sales Orders, Delivery Notes and Sales Invoices.

1. **Invoice the advance.** On a submitted Sales Order, choose **Create > Advance Invoice** and enter the percentage. Without an order, make a Sales Invoice with the "Advance Payment" item. Choose the Item Tax Template of the goods or services the advance is for. The amount is posted to Customer Advances, not to income.
2. **Record the payment** against the advance invoice, as for any invoice.
3. **Invoice the supply.** Make the final invoice with all its items at full price, then choose **Get Items From > Deduct Advance**, enter the amounts and submit.

In ERPNext the final invoice shows a negative line; it books the full income and clears Customer Advances. In the e-invoice there is no negative line: the advance is taken off the items with the same VAT category, in proportion to their value.

- An advance can be used in parts, and one invoice can deduct several advances.
- You cannot deduct more than is left, or use an advance from another customer or in another currency.
- An advance that was already used cannot be cancelled or credited. Credit the final invoice first.
- On an invoice whose prices include VAT, the negative line includes VAT too. You still enter the amount before VAT.
- Additional discounts cannot be combined with a deduction.
- If the exchange rate changed since the advance, the difference stays in Customer Advances and needs a journal entry. The app warns you.

---

## 13. Freight, charges and discounts

**Charges** are the rows of the taxes table that are not VAT, for example freight.

- **With VAT:** put the charge above the VAT row and set the VAT row to **On Previous Row Total**. The charge then takes the VAT treatment of the items: if half the invoice is zero rated, half the freight is too.
- **Without VAT**, for example a government levy: choose **UAE VAT Category of This Charge** on the row, zero rated or out of scope.

A charge on reverse-charge items is not supported; add it as an item.

**Additional discounts** work on Net Total and on Grand Total. A discount marked **Is Cash or Non Trade Discount** does not reduce the VAT, so the e-invoice is blocked; record it when the customer pays.

---

## 14. Special transaction types

Tick these on the invoice's **UAE E-Invoice** tab. A credit note takes them from its original invoice. Several can apply to one invoice.

| Type | When | Also needed |
|---|---|---|
| Free Zone | The supplier, customer or place of supply is in a free zone | Beneficiary TRN/TIN, if it is not the customer |
| Deemed Supply | Free goods, gifts or private use that count as a taxable supply | At least one taxable line |
| Summary Invoice | One invoice for several supplies in a period | From Date and To Date; at least one taxable line |
| Continuous Supply | Recurring or milestone billing | Recommended: Billing Frequency, which needs From Date / To Date |
| Disclosed Agent Billing | You invoice as an agent, on behalf of a principal | Principal TRN |
| Supply Through E-Commerce | Sold through an online shop or platform | A complete delivery address |

---

## 15. Check that you are ready

Open the report **UAE E-Invoice Readiness** before you go live, and again after adding many customers or items. It lists what is missing on your company, customers, units, items and VAT templates, with a link to each record. It also tries your most recent invoices against the UAE rules **without sending them**, so you see what would be refused.

Work until nothing is left under **Must Fix**. A submitted invoice cannot be corrected, so problems found only on older invoices are listed under **Check**: make a new invoice and run the report again to see whether the setup is right now.

---

## 16. What is not supported yet

These are blocked with a clear message, so they cannot be sent incorrectly:

- The profit margin scheme: ERPNext cannot calculate VAT on the margin.
- Payments allocated as advances without an advance invoice (section 12).
- Charges on reverse-charge items.
- Debit notes.
- Companies whose default currency is not AED.
- Self-billing.

Not blocked, but not sent: service accounting codes (item type S or B), until the UAE publishes the code list version. Goods (G) with an HS code are sent.
