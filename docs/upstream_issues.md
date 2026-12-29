# Upstream issues

Problems found in Frappe/ERPNext while building this app, written up for reporting to
https://github.com/frappe/erpnext/issues. Each entry is self-contained so it can be
pasted into an issue.

---

## 1. UAE: zero-rated item charged 5% VAT when an invoice is created with explicit tax rows

### Versions

Reproduced on both:

- ERPNext 15.122.0 / Frappe 15.123.0
- ERPNext 16.50.0 / Frappe 16.52.0

### Summary

The setup wizard for a company in the United Arab Emirates creates separate tax accounts and templates per VAT category: `VAT 5%`, `VAT Zero` and `VAT Exempted`. Each Item Tax Template sets a rate only on its own account (for example `UAE VAT Zero` sets 0% on `VAT Zero`).

When a Sales Invoice is created with its tax rows given explicitly, as Data Import, the REST API or integrations do, and those rows come from the `UAE VAT 5%` sales template, an item that uses the `UAE VAT Zero` item tax template is charged 5%. Its template has no entry for the `VAT 5%` account, so the line falls back to that row's 5% rate. There is no warning, and the invoice saves and submits with VAT on a zero-rated supply.

In the desk UI the same invoice comes out right, because selecting the sales template loads the rows through `set_taxes()`, which also adds a `VAT Zero` row for the item's template. The setting *Accounts Settings > Automatically add Taxes and Charges from Item Tax Template* does not change the server-side result.

### Steps to reproduce

1. Create a new site with ERPNext and complete the setup wizard with country **United Arab Emirates**, currency AED (company abbreviation `UTT` below).
2. Run this in `bench --site <site> console`:

```python
import frappe

company = frappe.db.get_value("Company", {}, "name")
customer = frappe.get_doc(
	{"doctype": "Customer", "customer_name": "Repro Customer", "customer_type": "Company"}
).insert()
for code, template in (("REPRO-STD", "UAE VAT 5% - UTT"), ("REPRO-ZERO", "UAE VAT Zero - UTT")):
	frappe.get_doc({
		"doctype": "Item", "item_code": code, "item_group": "All Item Groups", "stock_uom": "Nos",
		"is_stock_item": 0, "taxes": [{"item_tax_template": template}],
	}).insert()

si = frappe.get_doc({
	"doctype": "Sales Invoice",
	"company": company,
	"customer": customer.name,
	"items": [
		{"item_code": "REPRO-STD", "qty": 1, "rate": 100},
		{"item_code": "REPRO-ZERO", "qty": 1, "rate": 100},
	],
	# The rows of the "UAE VAT 5% - UTT" Sales Taxes and Charges Template:
	"taxes": [{"charge_type": "On Net Total", "account_head": "VAT 5% - UTT", "rate": 5, "description": "VAT 5%"}],
}).insert()

print(si.total_taxes_and_charges)
for item in si.items:
	print(item.item_code, item.item_tax_rate)
frappe.db.rollback()
```

### Expected

`total_taxes_and_charges` is **5.00**: VAT on `REPRO-STD` only. `REPRO-ZERO` uses the `UAE VAT Zero` item tax template and is a zero-rated supply.

### Actual

`total_taxes_and_charges` is **10.00**: both lines are charged 5%.

Output on v15:

```
10.0
REPRO-STD {"VAT 5% - UTT": 5.0}
REPRO-ZERO {"VAT Zero - UTT": 0.0}
```

Output on v16. Here the zero-rated item's `item_tax_rate` even records 5% on `VAT 5% - UTT`:

```
10.0
REPRO-STD {"VAT 5% - UTT": 5.0}
REPRO-ZERO {"VAT 5% - UTT": 5, "VAT Zero - UTT": 0.0}
```

### Notes

- Falling back to the tax row's rate for accounts an Item Tax Template does not list may be intended. The problem is the combination with the UAE regional templates, which give each category its own account, so the zero-rated and exempt templates never cover the account the standard sales template uses.
- Possible fixes:
  - Have the UAE `VAT Zero` and `VAT Exempted` item tax templates also set 0% on the `VAT 5%` account.
  - Or treat an item's tax template as authoritative for accounts of the same tax type.
  - Or warn when a line's item tax template does not cover a tax row that taxes it.
- Under the UAE e-invoicing mandate this matters more than before. The invoice is sent to the FTA with the VAT as computed, so an incorrect charge on a zero-rated supply is reported.
- Workaround used in our app: one VAT account, with Item Tax Templates that set 5% or 0% on that account. Our app also blocks e-invoicing a document whose zero-rated, exempt, out-of-scope or reverse-charge line carries VAT, naming the item and tax row.

---

## 2. Grand Total does not equal net total plus taxes

### Versions

Seen on ERPNext v15 and v16 while testing with random invoices.

### Summary

A Sales Invoice with a percentage discount on **Grand Total** and an **Actual** charge can end with a Grand Total that differs from net total plus taxes by several cents. Example on v16: net total 10,428.19, freight 16.66, VAT 0.23, which is 10,445.08, but the Grand Total is 10,445.14.

### Steps to reproduce

1. Five items: 3 x 0.102 (reverse charge, 0%), 1.333 x 8,454.441 (exempt), 0.5 x 0.56, 7 x 0.239 and 10 x 0.31 (5%).
2. Taxes: Actual 16.66 on an income account, then 5% VAT On Previous Row Total.
3. Apply Additional Discount On Grand Total, 7.5%. Save.

### Effect here

An e-invoice must add up, so `mapping.py` refuses such an invoice and suggests a discount on Net Total.
