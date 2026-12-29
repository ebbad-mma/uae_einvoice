"""One-click VAT setup: the templates of user guide section 3, on one VAT account.

ERPNext's own UAE templates put each category on its own account, which can charge 5% on
zero-rated items (docs/upstream_issues.md). They are left alone; these are added beside
them. Safe to run again: a template that already does the job is kept."""

from __future__ import annotations

import frappe
from frappe import _
from frappe.utils import cint, flt

from uae_einvoice.einvoice.api import require_manager

SETTINGS = "UAE E-Invoice Settings"
STANDARD_RATE = 5
TITLES = {
	"S": "E-Invoice Standard Rated",
	"Z": "E-Invoice Zero Rated",
	"O": "E-Invoice Out of Scope",
	"AE": "E-Invoice Reverse Charge",
	"E": "E-Invoice Exempt",
}
SALES_TITLE = "E-Invoice VAT 5%"


@frappe.whitelist()
def suggest_vat_account(company: str) -> str | None:
	"""The output VAT account to offer in the dialog; the user can pick another."""
	require_manager()
	frappe.has_permission("Company", "read", doc=company, throw=True)
	chosen = frappe.db.get_value(
		"UAE E-Invoice VAT Account", {"company": company, "parent": SETTINGS}, "account"
	)
	if chosen:
		return chosen
	filters = {"company": company, "is_group": 0, "disabled": 0, "root_type": "Liability"}
	for name in ("VAT 5%", "Output VAT 5%", "Output VAT", "VAT"):
		if account := frappe.db.get_value("Account", {**filters, "account_name": name}):
			return account
	matches = frappe.get_all(
		"Account", filters={**filters, "account_type": "Tax", "tax_rate": STANDARD_RATE}, pluck="name"
	)
	return matches[0] if len(matches) == 1 else None


@frappe.whitelist(methods=["POST"])
def setup_vat(
	company: str, vat_account: str, exemption_reason: str | None = None, make_default: int | str = 0
) -> dict:
	require_manager()
	account = frappe.db.get_value("Account", vat_account, ["company", "is_group", "root_type"], as_dict=True)
	if not account or account.company != company or account.is_group or account.root_type != "Liability":
		frappe.throw(
			_("{0} must be a liability account of {1}, and not a group.").format(
				frappe.bold(vat_account), company
			)
		)

	categories = ["S", "Z", "O", "AE"] + (["E"] if exemption_reason else [])
	templates = {code: _item_template(company, vat_account, code, exemption_reason) for code in categories}
	sales_template = _sales_template(company, vat_account)
	if cint(make_default):
		doc = frappe.get_doc("Sales Taxes and Charges Template", sales_template)
		if not doc.is_default:
			doc.is_default = 1
			doc.flags.ignore_permissions = True
			doc.save()

	settings = frappe.get_doc(SETTINGS)
	if vat_account not in settings.get_vat_accounts(company):
		settings.append("vat_accounts", {"company": company, "account": vat_account})
		settings.flags.ignore_permissions = True
		settings.save()
	return {"item_tax_templates": templates, "sales_template": sales_template}


def _item_template(company, vat_account, code, exemption_reason):
	filters = {"company": company, "uae_vat_category": code, "disabled": 0}
	if code == "E":
		filters["uae_exemption_reason_code"] = exemption_reason
	rate = STANDARD_RATE if code == "S" else 0
	for name in frappe.get_all("Item Tax Template", filters=filters, pluck="name", order_by="creation"):
		rows = frappe.get_all(
			"Item Tax Template Detail", filters={"parent": name}, fields=["tax_type", "tax_rate"]
		)
		if len(rows) == 1 and rows[0].tax_type == vat_account and flt(rows[0].tax_rate) == rate:
			return name
	doc = frappe.get_doc(
		{
			"doctype": "Item Tax Template",
			"title": _free_title("Item Tax Template", company, TITLES[code]),
			"company": company,
			"uae_vat_category": code,
			"uae_exemption_reason_code": exemption_reason if code == "E" else None,
			"taxes": [{"tax_type": vat_account, "tax_rate": rate}],
		}
	)
	return doc.insert(ignore_permissions=True).name


def _sales_template(company, vat_account):
	doctype = "Sales Taxes and Charges Template"
	for name in frappe.get_all(
		doctype,
		filters={"company": company, "uae_default_vat_category": "S", "disabled": 0},
		pluck="name",
		order_by="is_default desc, creation",
	):
		rows = frappe.get_all(
			"Sales Taxes and Charges",
			filters={"parent": name, "parenttype": doctype},
			fields=["account_head", "charge_type", "rate"],
		)
		if [(r.account_head, r.charge_type, flt(r.rate)) for r in rows] == [
			(vat_account, "On Net Total", STANDARD_RATE)
		]:
			return name
	doc = frappe.get_doc(
		{
			"doctype": doctype,
			"title": _free_title(doctype, company, SALES_TITLE),
			"company": company,
			"uae_default_vat_category": "S",
			"taxes": [
				{
					"charge_type": "On Net Total",
					"account_head": vat_account,
					"rate": STANDARD_RATE,
					"description": "VAT 5%",
				}
			],
		}
	)
	return doc.insert(ignore_permissions=True).name


def _free_title(doctype, company, title):
	"""A template of ours that was changed by hand is never overwritten."""
	used = set(frappe.get_all(doctype, filters={"company": company}, pluck="title"))
	number, candidate = 2, title
	while candidate in used:
		candidate, number = f"{title} {number}", number + 1
	return candidate
