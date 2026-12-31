"""Masters for mapping and flow tests, created idempotently on the bootstrapped UAE company.

Tax setup uses one VAT account with Item Tax Templates that set 5% or 0% on it. ERPNext's
own UAE templates put each category on a separate account, which makes ERPNext charge 5%
on zero-rated items in a mixed invoice; see the user guide.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

import frappe
from frappe.utils import add_days, nowdate

from uae_einvoice.tests.bootstrap import ABBR, COMPANY, COMPANY_TRN

VAT_ACCOUNT = f"VAT 5% - {ABBR}"
TEMPLATE = {code: f"_UAE {code} - {ABBR}" for code in ("S", "Z", "E", "O", "AE")}
TAXES_TEMPLATE = f"_UAE VAT - {ABBR}"

CUSTOMER_ONBOARDED = "_UAE Customer Onboarded"
CUSTOMER_NOT_ONBOARDED = "_UAE Customer Not Onboarded"
CUSTOMER_FOREIGN = "_UAE Customer Australia"

ITEM_GOODS = "_UAE Goods"
ITEM_SERVICE = "_UAE Service"
ITEM_RCM = "_UAE Phone RCM"
ITEM_RCM_NO_GTIN = "_UAE Phone RCM No GTIN"
GTIN = "4006381333931"
PURCHASE_GTIN = "5901234123457"

SUPPLIER = "_UAE Supplier Trading"
SUPPLIER_TRN = "100777777700003"
SUPPLIER_PART_NO = "SUP-GOODS-1"
ITEM_PURCHASED_GTIN = "_UAE Purchased Phone"
ITEM_PURCHASED_MIXED = "_UAE Purchased Mixed"
SUPPLIER_PART_NO_MIXED = "SUP-MIXED-1"
PURCHASE_TAXES_TEMPLATE = f"_UAE Input VAT - {ABBR}"
HS_CODE = "85171300"


def ensure(doctype: str, name: str, values: dict):
	if frappe.db.exists(doctype, name):
		return frappe.get_doc(doctype, name)
	return frappe.get_doc({"doctype": doctype, **values}).insert(ignore_permissions=True)


def ensure_fiscal_year():
	"""The test site is set up once, but the tests must also pass in the years after that."""
	from frappe.utils import getdate

	year = getdate().year
	if not frappe.db.exists(
		"Fiscal Year", {"year_start_date": ["<=", getdate()], "year_end_date": [">=", getdate()]}
	):
		frappe.get_doc(
			{
				"doctype": "Fiscal Year",
				"year": str(year),
				"year_start_date": f"{year}-01-01",
				"year_end_date": f"{year}-12-31",
			}
		).insert()


def setup_world():
	ensure_fiscal_year()
	company = frappe.get_doc("Company", COMPANY)
	company.update(
		{
			"tax_id": COMPANY_TRN,
			"uae_legal_reg_type": "TL",
			"uae_legal_reg_id": "CN-1234567",
			"uae_legal_reg_authority": "Dubai Economy and Tourism",
			"phone_no": "+971 4 123 4500",
			"email": "accounts@uaetest.example",
		}
	)
	company.save()
	address(f"{COMPANY} Address", "Company", COMPANY, "Sheikh Zayed Road", "Dubai", "DXB", is_company=True)

	for code, rate in (("S", 5), ("Z", 0), ("E", 0), ("O", 0), ("AE", 0)):
		ensure(
			"Item Tax Template",
			TEMPLATE[code],
			{
				"title": f"_UAE {code}",
				"company": COMPANY,
				"uae_vat_category": code,
				"uae_exemption_reason_code": "DL8.46.1" if code == "E" else None,
				"taxes": [{"tax_type": VAT_ACCOUNT, "tax_rate": rate}],
			},
		)
	ensure(
		"Sales Taxes and Charges Template",
		TAXES_TEMPLATE,
		{
			"title": "_UAE VAT",
			"company": COMPANY,
			"uae_default_vat_category": "S",
			"taxes": [
				{
					"charge_type": "On Net Total",
					"account_head": VAT_ACCOUNT,
					"rate": 5,
					"description": "VAT 5%",
				}
			],
		},
	)

	ensure("Customs Tariff Number", HS_CODE, {"tariff_number": HS_CODE, "description": "Telephones"})
	item(ITEM_GOODS, "S", uae_item_type="G", customs_tariff_number=HS_CODE)
	item(ITEM_SERVICE, "S")
	item(ITEM_RCM, "AE", uae_rcm_goods_type="DL8.48.8.2", barcodes=[{"barcode": GTIN, "barcode_type": "EAN"}])
	item(ITEM_RCM_NO_GTIN, "AE", uae_rcm_goods_type="DL8.48.8.2")
	for code in ("Z", "E", "O"):
		item(f"_UAE Item {code}", code)

	customer(
		CUSTOMER_ONBOARDED,
		"100987654300003",
		uae_peppol_endpoint="1009876543",
		uae_legal_reg_type="TL",
		uae_legal_reg_id="CN-7654321",
		uae_legal_reg_authority="Abu Dhabi Department of Economic Development",
	)
	address(
		f"{CUSTOMER_ONBOARDED} Address", "Customer", CUSTOMER_ONBOARDED, "Corniche Road", "Abu Dhabi", "AUH"
	)
	customer(
		CUSTOMER_NOT_ONBOARDED,
		"100555555500003",
		uae_legal_reg_type="TL",
		uae_legal_reg_id="CN-5555555",
		uae_legal_reg_authority="Sharjah Economic Development Department",
	)
	address(
		f"{CUSTOMER_NOT_ONBOARDED} Address",
		"Customer",
		CUSTOMER_NOT_ONBOARDED,
		"Al Wahda Street",
		"Sharjah",
		"SHJ",
	)
	usd_debtors = ensure(
		"Account",
		f"Debtors USD - {ABBR}",
		{
			"account_name": "Debtors USD",
			"company": COMPANY,
			"parent_account": frappe.db.get_value(
				"Account", {"company": COMPANY, "account_type": "Receivable", "is_group": 1}, "name"
			)
			or f"Accounts Receivable - {ABBR}",
			"account_type": "Receivable",
			"account_currency": "USD",
		},
	)
	customer(
		CUSTOMER_FOREIGN,
		None,
		uae_legal_reg_id="ABN51824753556",
		default_currency="USD",
		accounts=[{"company": COMPANY, "account": usd_debtors.name}],
	)
	address(
		f"{CUSTOMER_FOREIGN} Address",
		"Customer",
		CUSTOMER_FOREIGN,
		"1 Hay Street",
		"Perth",
		None,
		country="Australia",
		state="WA",
		pincode="6000",
	)

	# Inbound: a supplier that sends us e-invoices, and how its lines map to our items.
	ensure(
		"Supplier",
		SUPPLIER,
		{
			"supplier_name": SUPPLIER,
			"supplier_type": "Company",
			"tax_id": SUPPLIER_TRN,
			"uae_peppol_scheme": "0235",
			"uae_peppol_endpoint": SUPPLIER_TRN[:10],
		},
	)
	goods = frappe.get_doc("Item", ITEM_GOODS)
	if not any(r.supplier == SUPPLIER for r in goods.get("supplier_items") or []):
		goods.append("supplier_items", {"supplier": SUPPLIER, "supplier_part_no": SUPPLIER_PART_NO})
		goods.is_purchase_item = 1
		goods.save()
	item(
		ITEM_PURCHASED_GTIN,
		"S",
		is_purchase_item=1,
		barcodes=[{"barcode": PURCHASE_GTIN, "barcode_type": "EAN"}],
	)
	# Bought both standard-rated and zero-rated, so both templates are allowed on it.
	mixed = item(ITEM_PURCHASED_MIXED, "S", is_purchase_item=1)
	if len(mixed.taxes) == 1:
		mixed.append("taxes", {"item_tax_template": TEMPLATE["Z"]})
		mixed.append("supplier_items", {"supplier": SUPPLIER, "supplier_part_no": SUPPLIER_PART_NO_MIXED})
		mixed.save()
	ensure(
		"Purchase Taxes and Charges Template",
		PURCHASE_TAXES_TEMPLATE,
		{
			"title": "_UAE Input VAT",
			"company": COMPANY,
			"taxes": [
				{
					"category": "Total",
					"add_deduct_tax": "Add",
					"charge_type": "On Net Total",
					"account_head": VAT_ACCOUNT,
					"rate": 5,
					"description": "Input VAT 5%",
				}
			],
		},
	)

	frappe.db.set_value("Currency", "USD", "enabled", 1)
	settings = frappe.get_single("UAE E-Invoice Settings")
	settings.asp_adapter = "Mock"
	settings.enabled = 0  # tests that need the outbound flow enable it themselves
	settings.set(
		"companies",
		[
			{
				"company": COMPANY,
				"enabled": 1,
				"default_payment_means_code": "10",
				"purchase_taxes_template": PURCHASE_TAXES_TEMPLATE,
			}
		],
	)
	settings.inbound_fallback_item = None
	settings.set("vat_accounts", [{"company": COMPANY, "account": VAT_ACCOUNT}])
	settings.save()
	frappe.db.commit()  # nosemgrep: shared fixtures for all test classes


def item(code: str, category: str, **values):
	return ensure(
		"Item",
		code,
		{
			"item_code": code,
			"item_name": code.lstrip("_"),
			"description": f"<p>{code.lstrip('_')} description</p>",
			"item_group": "All Item Groups",
			"stock_uom": "Nos",
			"is_stock_item": 0,
			"is_sales_item": 1,
			"taxes": [{"item_tax_template": TEMPLATE[category]}],
			**values,
		},
	)


def customer(name: str, trn: str | None, **values):
	doc = ensure(
		"Customer",
		name,
		{"customer_name": name, "customer_type": "Company", "tax_id": trn, **values},
	)
	if values.get("accounts") and not doc.accounts:  # created by an earlier run without them
		doc.update({"accounts": values["accounts"], "default_currency": values.get("default_currency")})
		doc.save(ignore_permissions=True)
	return doc


def address(
	title,
	link_doctype,
	link_name,
	line1,
	city,
	emirate,
	country="United Arab Emirates",
	state=None,
	pincode=None,
	is_company=False,
):
	name = f"{title}-Billing"
	if frappe.db.exists("Address", name):
		return frappe.get_doc("Address", name)
	doc = frappe.get_doc(
		{
			"doctype": "Address",
			"address_title": title,
			"address_type": "Billing",
			"address_line1": line1,
			"city": city,
			"country": country,
			"state": state,
			"pincode": pincode,
			"uae_emirate": emirate,
			"is_your_company_address": int(is_company),
			"is_primary_address": 1,
			"links": [{"link_doctype": link_doctype, "link_name": link_name}],
		}
	)
	doc.insert(ignore_permissions=True)
	return doc


def make_invoice(customer: str, lines: list[tuple], submit: bool = True, **values):
	"""lines: (item_code, qty, rate[, price_list_rate[, uom]])."""
	si = frappe.get_doc(
		{
			"doctype": "Sales Invoice",
			"company": COMPANY,
			"customer": customer,
			"posting_date": nowdate(),
			"due_date": add_days(nowdate(), 30),
			"set_posting_time": 1,
			"currency": "AED",
			"conversion_rate": 1,
			"taxes_and_charges": TAXES_TEMPLATE,
			"items": [],
			**values,
		}
	)
	for line in lines:
		code, qty, rate, *rest = line
		# price_list_rate is always set, so a price ERPNext saved from an earlier invoice
		# ("update price list rate") cannot leak into the test.
		row = {"item_code": code, "qty": qty, "rate": rate, "price_list_rate": rate}
		if rest and rest[0] is not None:
			row["price_list_rate"] = rest[0]
			row["discount_percentage"] = float(
				(Decimal(str(rest[0])) - Decimal(str(rate))) / Decimal(str(rest[0])) * 100
			)
		if len(rest) > 1:
			row["uom"] = rest[1]
		si.append("items", row)
	si.set_taxes()
	si.uae_einvoice_uuid = str(uuid.uuid4())
	si.insert(ignore_permissions=True)
	if submit:
		si.submit()
	return si


def make_return(original, lines: list[tuple] | None = None, reason: str = "DL8.61.1.D", submit: bool = True):
	"""Credit note for an invoice. lines: (item_code, qty) to return part of it."""
	from erpnext.accounts.doctype.sales_invoice.sales_invoice import make_sales_return

	cn = make_sales_return(original.name)
	if lines:
		wanted = dict(lines)
		cn.items = [row for row in cn.items if row.item_code in wanted]
		for row in cn.items:
			row.qty = -abs(wanted[row.item_code])
	cn.uae_credit_reason = reason
	cn.uae_einvoice_uuid = str(uuid.uuid4())
	cn.insert(ignore_permissions=True)
	if submit:
		cn.submit()
	return cn
