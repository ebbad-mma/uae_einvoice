"""What still has to be fixed before a company's invoices can be sent.

Reads only. Two kinds of findings: missing setup and master data, and the result of a
trial run of recent invoices through the real mapping and validation, without sending."""

from __future__ import annotations

import re
import uuid

import frappe
from frappe import _
from frappe.utils import add_months, cint, nowdate, strip_html_tags

from uae_einvoice.einvoice import mapping
from uae_einvoice.einvoice.serializer import to_xml
from uae_einvoice.einvoice.validation import validate
from uae_einvoice.validators import is_valid_tin, is_valid_trn

SETTINGS = mapping.SETTINGS
UAE = mapping.UAE
MAX_INVOICES = 100
BLOCKING, WARNING = "Must Fix", "Check"


def check(company: str, months: int = 12, invoices: int = 20) -> list[dict]:
	findings = Findings()
	settings = frappe.get_cached_doc(SETTINGS)
	since = add_months(nowdate(), -max(cint(months), 1))
	check_company(company, settings, findings)
	check_templates(company, since, findings)
	check_customers(company, since, findings)
	check_items(company, since, findings)
	try_recent_invoices(company, settings, min(cint(invoices), MAX_INVOICES), findings)
	return sorted(findings, key=lambda f: f["severity"] != BLOCKING)


class Findings(list):
	def add(self, severity, area, doctype, name, problem):
		self.append(
			{"severity": severity, "area": area, "doctype": doctype, "record": name, "problem": problem}
		)


def check_company(company, settings, findings):
	doc = frappe.get_cached_doc("Company", company)
	area = _("Company")

	def add(problem, doctype="Company", name=company, severity=BLOCKING):
		findings.add(severity, area, doctype, name, problem)

	row = settings.get_company_row(company)
	if not row:
		add(_("Not enabled in the companies table."), SETTINGS, SETTINGS)
	elif not row.default_payment_means_code:
		add(_("Set a Default Payment Means."), SETTINGS, SETTINGS)
	if not settings.enabled:
		add(_("E-invoicing is switched off."), SETTINGS, SETTINGS, WARNING)
	if settings.environment != "Production":
		add(_("Connected to the sandbox: e-invoices are tests only."), SETTINGS, SETTINGS, WARNING)
	if doc.default_currency != "AED":
		add(_("Only companies with AED as default currency are supported."))
	if doc.tax_id and not is_valid_trn(doc.tax_id):
		add(_("The Tax ID is not a valid TRN."))
	if not doc.tax_id and not is_valid_tin(doc.get("uae_tin")):
		add(_("Enter the TRN in Tax ID or, if not registered for VAT, the UAE TIN."))
	if doc.tax_id and not settings.get_vat_accounts(company):
		add(_("No VAT accounts are set."), SETTINGS, SETTINGS)
	if not doc.get("uae_legal_reg_type") or not doc.get("uae_legal_reg_id"):
		add(_("Set the Legal Registration Type and Number."))
	elif doc.uae_legal_reg_type == "TL" and not doc.get("uae_legal_reg_authority"):
		add(_("Set the Licence Issuing Authority."))
	addresses = _addresses("Company", [company]).get(company)
	if not addresses:
		add(_("Has no address. Add one on the Company and select its Emirate."))
	else:
		for problem in _address_problems(addresses[0]):
			add(problem, "Address", addresses[0].name)
	if frappe.db.get_single_value("Accounts Settings", "round_row_wise_tax"):
		add(
			_("Round Tax Amount Row-wise can block invoices with many lines."),
			"Accounts Settings",
			"Accounts Settings",
			WARNING,
		)


def check_templates(company, since, findings):
	"""Only templates in use matter: ERPNext adds a dozen to every UAE company, and most
	companies never use them."""
	area = _("VAT")
	used = frappe.db.sql_list(
		"""select distinct tax.item_tax_template from `tabItem Tax` tax where tax.parenttype in ('Item', 'Item Group')
		union select distinct item.item_tax_template from `tabSales Invoice Item` item
			inner join `tabSales Invoice` si on si.name = item.parent
			where si.company = %(company)s and si.docstatus = 1 and si.posting_date >= %(since)s""",
		{"company": company, "since": since},
	)
	for name in _without_category("Item Tax Template", "uae_vat_category", company, used):
		findings.add(WARNING, area, "Item Tax Template", name, _("Has no UAE VAT category."))

	doctype, field = "Sales Taxes and Charges Template", "uae_default_vat_category"
	if not frappe.db.exists(doctype, {"company": company, "disabled": 0, field: ["is", "set"]}):
		findings.add(
			WARNING,
			area,
			SETTINGS,
			SETTINGS,
			_("No tax template has a UAE VAT category yet. Use the Set Up VAT button in the settings."),
		)
	used = frappe.get_all(
		"Sales Invoice",
		filters={"company": company, "docstatus": 1, "posting_date": [">=", since]},
		pluck="taxes_and_charges",
		distinct=True,
		order_by=None,
	) + frappe.get_all(doctype, filters={"company": company, "is_default": 1}, pluck="name")
	for name in _without_category(doctype, field, company, used):
		findings.add(WARNING, area, doctype, name, _("Has no UAE VAT category."))


def _without_category(doctype, field, company, names):
	names = [name for name in names if name]
	return frappe.get_all(
		doctype,
		filters={"name": ["in", names or [""]], "company": company, "disabled": 0, field: ["is", "not set"]},
		pluck="name",
		order_by="name",
	)


def check_customers(company, since, findings):
	"""Customers invoiced recently: the ones whose next invoice will be an e-invoice."""
	names = frappe.get_all(
		"Sales Invoice",
		filters={"company": company, "docstatus": 1, "posting_date": [">=", since]},
		pluck="customer",
		distinct=True,
		order_by=None,
	)
	if not names:
		return
	customers = frappe.get_all(
		"Customer",
		filters={"name": ["in", names], "disabled": 0, "uae_einvoice_not_applicable": 0},
		fields=["name", "customer_type", "tax_id", "uae_tin", "uae_peppol_endpoint"],
	)
	addresses = _addresses("Customer", [c.name for c in customers])
	area = _("Customer")
	for customer in customers:
		own = addresses.get(customer.name)
		if not own:
			findings.add(BLOCKING, area, "Customer", customer.name, _("Has no address. Add one on the Customer."))
			continue
		for problem in _address_problems(own[0]):
			findings.add(BLOCKING, area, "Address", own[0].name, problem)
		if own[0].country != UAE:
			continue  # exports need no tax number; other cases show up in the trial run
		if customer.tax_id and not is_valid_trn(customer.tax_id):
			findings.add(BLOCKING, area, "Customer", customer.name, _("The Tax ID is not a valid TRN."))
		elif not (customer.tax_id or customer.uae_tin):
			hint = (
				_("Consumers are outside e-invoicing: mark them as e-invoicing not applicable.")
				if customer.customer_type == "Individual"
				else _("Enter the TRN in Tax ID, or the UAE TIN.")
			)
			findings.add(BLOCKING, area, "Customer", customer.name, _("Has no tax number.") + " " + hint)
		elif not customer.uae_peppol_endpoint:
			findings.add(
				WARNING,
				area,
				"Customer",
				customer.name,
				_("Has no Peppol Endpoint ID: treated as not on e-invoicing yet. Ask them for it."),
			)


def check_items(company, since, findings):
	sold = frappe.db.sql(
		"""select distinct item.item_code, item.uom from `tabSales Invoice Item` item
		inner join `tabSales Invoice` si on si.name = item.parent
		where si.company = %s and si.docstatus = 1 and si.posting_date >= %s""",
		(company, since),
		as_dict=True,
	)
	for uom in sorted({row.uom for row in sold if row.uom}):
		if not frappe.db.get_value("UOM", uom, "uae_unece_code"):
			findings.add(BLOCKING, _("Unit"), "UOM", uom, _("Has no UN/ECE Unit Code."))

	items = sorted({row.item_code for row in sold if row.item_code})
	if not items:
		return
	reverse_charge = set(
		frappe.get_all(
			"Item Tax Template", filters={"company": company, "uae_vat_category": "AE"}, pluck="name"
		)
	)
	templates: dict[str, set] = {}
	for row in frappe.get_all(
		"Item Tax",
		filters={"parenttype": "Item", "parent": ["in", items]},
		fields=["parent", "item_tax_template"],
	):
		templates.setdefault(row.parent, set()).add(row.item_tax_template)
	with_gtin = {
		row.parent
		for row in frappe.get_all(
			"Item Barcode",
			filters={"parent": ["in", items]},
			fields=["parent", "barcode", "barcode_type"],
		)
		if mapping.find_gtin([row])
	}
	for name in items:
		if not templates.get(name, set()) & reverse_charge:
			continue
		if name not in with_gtin:
			findings.add(BLOCKING, _("Item"), "Item", name, _("Reverse-charge item without a GTIN barcode."))
		if not frappe.get_cached_value("Item", name, "uae_rcm_goods_type"):
			findings.add(BLOCKING, _("Item"), "Item", name, _("Needs a Reverse Charge Goods Type."))


def try_recent_invoices(company, settings, limit, findings):
	"""Build and validate the latest invoices in memory. Nothing is saved or sent.

	A submitted invoice cannot be corrected, so one from before the setup was finished would
	stay on the list for good. Only the latest invoice shows how the setup works now."""
	if limit <= 0 or not settings.get_company_row(company):
		return
	names = frappe.get_all(
		"Sales Invoice",
		filters={"company": company, "docstatus": 1},
		pluck="name",
		order_by="posting_date desc, creation desc",
		limit=limit,
	)
	area, passed = _("Trial run"), 0
	found: dict[str, list[str]] = {}
	latest = None
	for name in names:
		try:
			problems = invoice_problems(frappe.get_doc("Sales Invoice", name), settings)
		except mapping.NotApplicable:
			continue
		latest = latest or name
		if problems:
			for problem in dict.fromkeys(problems):
				found.setdefault(problem, []).append(name)
		else:
			passed += 1
	for problem, invoices in found.items():
		if len(invoices) > 1:
			problem += " " + _("(The same in {0} more invoices.)").format(len(invoices) - 1)
		if invoices[0] != latest:
			problem = _("Older invoice, newer ones may already be right:") + " " + problem
		findings.add(BLOCKING if invoices[0] == latest else WARNING, area, "Sales Invoice", invoices[0], problem)
	if passed:
		findings.add(
			"OK",
			area,
			"",
			"",
			_("{0} of the last {1} invoices would be valid e-invoices.").format(passed, len(names)),
		)


def invoice_problems(si, settings) -> list[str]:
	"""Why this invoice would be refused as an e-invoice. Built in memory only."""
	si.uae_einvoice_uuid = si.uae_einvoice_uuid or str(uuid.uuid4())
	try:
		report = validate(to_xml(mapping.build(si, settings)))
		problems = [f"{f.rule_id}: {f.message}" for f in report.errors]
	except mapping.NotApplicable:
		raise
	except frappe.ValidationError as e:
		problems = [strip_html_tags(p) for p in re.findall(r"<li>(.*?)</li>", str(e), re.S)] or [
			strip_html_tags(str(e))
		]
	except Exception as e:
		problems = [_("Unexpected error: {0}").format(f"{type(e).__name__}: {e}")]
	frappe.clear_messages()
	return problems


def _addresses(doctype: str, names: list[str]) -> dict[str, list]:
	"""Addresses per party, primary and billing first (the one ERPNext would pick)."""
	if not names:
		return {}
	rows = frappe.db.sql(
		"""select link.link_name, a.name, a.address_line1, a.city, a.country, a.state, a.uae_emirate
		from `tabDynamic Link` link inner join `tabAddress` a on a.name = link.parent
		where link.parenttype = 'Address' and link.link_doctype = %s and link.link_name in %s
			and ifnull(a.disabled, 0) = 0
		order by a.is_primary_address desc, a.address_type = 'Billing' desc, a.creation""",
		(doctype, names),
		as_dict=True,
	)
	result: dict[str, list] = {}
	for row in rows:
		result.setdefault(row.link_name, []).append(row)
	return result


def _address_problems(address) -> list[str]:
	missing = [
		label
		for value, label in ((address.address_line1, _("Address Line 1")), (address.city, _("City")))
		if not value
	]
	if address.country == UAE and not address.uae_emirate:
		missing.append(_("Emirate"))
	if address.country != UAE and not address.state:
		missing.append(_("State/Province"))
	return [_("Missing: {0}.").format(", ".join(missing))] if missing else []


def summary(findings: list[dict]) -> list[dict]:
	must_fix = sum(f["severity"] == BLOCKING for f in findings)
	return [
		{"label": _("Must Fix"), "value": must_fix, "indicator": "Red" if must_fix else "Green"},
		{
			"label": _("Check"),
			"value": sum(f["severity"] == WARNING for f in findings),
			"indicator": "Orange",
		},
	]
