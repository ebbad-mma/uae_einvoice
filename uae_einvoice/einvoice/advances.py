"""Customer advances (MoF guidelines V2.1, Appendix 5).

1. The advance is an ordinary tax invoice for the advance item. Its net amount is posted
   to a liability account (Customer Advances), so it is not income yet.
2. The final invoice carries the full supply plus one negative line per advance, linked to
   the advance invoice. ERPNext then books the full income, clears the liability and
   charges VAT on the balance only. The e-invoice has no negative line: mapping.py deducts
   the advance from the lines with the same VAT category and refers to the advance invoice.

ERPNext refuses negative rates unless Selling Settings allows them for everybody. Setting
up advances switches that on, and check_negative_rates keeps refusing every negative rate
that is not an advance deduction, so the original protection stays.
"""

from __future__ import annotations

import frappe
from frappe import _
from frappe.utils import flt, get_link_to_form
from frappe.utils.nestedset import get_root_of

SETTINGS = "UAE E-Invoice Settings"
ADVANCE_ITEM = "Advance Payment"
ADVANCE_ACCOUNT = "Customer Advances"
# Reverse charge has no VAT to invoice in advance the same way; it is not supported yet.
ADVANCE_CATEGORIES = ("S", "Z", "E", "O")
# One cent: with prices including VAT, ERPNext carries the rounding of one line to the next, so
# the net amount of a deduction can be a cent more or less than what was entered.
TOLERANCE = 0.014


def company_config(company: str):
	return next((r for r in frappe.get_cached_doc(SETTINGS).companies if r.company == company), None)


def has_deductions(doc) -> bool:
	return any(row.get("uae_advance_invoice") for row in doc.get("items") or [])


# Balances ---------------------------------------------------------------------------


def balances(advance_invoice: str, exclude: str | None = None, lock: bool = False) -> dict:
	"""Net amount still to be deducted, per Item Tax Template, in the invoice currency.

	Credit notes need no special case: one against the advance invoice carries negative net
	amounts, one against a final invoice carries the deduction with a positive net amount."""
	rows = frappe.db.sql(
		"""select ifnull(item.item_tax_template, '') as template, item.net_amount
		from `tabSales Invoice Item` item
		inner join `tabSales Invoice` si on si.name = item.parent
		where si.docstatus = 1 and si.name != %(exclude)s
			and (
				(item.uae_is_advance = 1 and (si.name = %(advance)s or si.return_against = %(advance)s))
				or item.uae_advance_invoice = %(advance)s
			)"""
		+ (" for update" if lock else ""),
		{"advance": advance_invoice, "exclude": exclude or ""},
		as_dict=True,
	)
	result: dict[str, float] = {}
	for row in rows:
		result[row.template] = result.get(row.template, 0) + flt(row.net_amount)
	return {template: flt(amount, 2) for template, amount in result.items()}


@frappe.whitelist()
def get_open_advances(
	company: str, customer: str, currency: str, exclude: str | None = None, sales_orders: str | None = None
) -> list[dict]:
	"""Advance invoices of this customer with something left to deduct."""
	frappe.has_permission("Sales Invoice", "create", throw=True)
	orders = set(frappe.parse_json(sales_orders) or []) if sales_orders else set()
	invoices = frappe.get_list(
		"Sales Invoice",
		filters={
			"company": company,
			"customer": customer,
			"currency": currency,
			"docstatus": 1,
			"is_return": 0,
			"name": ["in", _advance_invoice_names(company, customer)],
		},
		fields=["name", "posting_date", "conversion_rate", "outstanding_amount"],
		order_by="posting_date asc, creation asc",
		limit_page_length=0,
	)
	result = []
	for invoice in invoices:
		left = balances(invoice.name, exclude=exclude)
		for row in _advance_rows(invoice.name):
			template = row.item_tax_template or ""
			amount = left.pop(template, 0)  # one entry per template, even with several rows
			if amount <= TOLERANCE:
				continue
			result.append(
				{
					"advance_invoice": invoice.name,
					"posting_date": invoice.posting_date,
					"conversion_rate": invoice.conversion_rate,
					"unpaid": flt(invoice.outstanding_amount),
					"available": amount,
					"same_order": int(bool(row.uae_advance_sales_order in orders)),
					**{
						k: row[k]
						for k in (
							"item_code",
							"item_name",
							"uom",
							"income_account",
							"cost_center",
							"item_tax_template",
							"item_tax_rate",
							"uae_advance_sales_order",
						)
					},
				}
			)
	return sorted(result, key=lambda r: -r["same_order"])


def _advance_invoice_names(company: str, customer: str) -> list[str]:
	return frappe.db.sql_list(
		"""select distinct si.name from `tabSales Invoice` si
		inner join `tabSales Invoice Item` item on item.parent = si.name
		where si.company = %s and si.customer = %s and si.docstatus = 1 and si.is_return = 0
			and item.uae_is_advance = 1""",
		(company, customer),
	) or [""]


def _advance_rows(advance_invoice: str) -> list:
	return frappe.get_all(
		"Sales Invoice Item",
		filters={"parent": advance_invoice, "uae_is_advance": 1},
		fields=[
			"item_code",
			"item_name",
			"uom",
			"income_account",
			"cost_center",
			"item_tax_template",
			"item_tax_rate",
			"uae_advance_sales_order",
		],
		order_by="idx",
	)


# Document events --------------------------------------------------------------------


def check_negative_rates(doc, method=None):
	"""Sales Order, Delivery Note and Sales Invoice validate."""
	if not frappe.db.get_single_value(SETTINGS, "restrict_negative_rates"):
		return
	for row in doc.get("items") or []:
		if flt(row.rate) < 0 and not row.get("uae_advance_invoice"):
			frappe.throw(
				_(
					"Row {0}: the rate of {1} is negative. Negative rates are only allowed for customer "
					"advances. On a Sales Invoice, use the Deduct Advance button."
				).format(row.idx, frappe.bold(row.item_code or row.item_name)),
				title=_("Negative rate"),
			)


def validate_sales_invoice(doc, method=None):
	restore_links(doc)
	mark_advance_rows(doc)
	check_negative_rates(doc)
	if not has_deductions(doc):
		return
	if flt(doc.discount_amount) or flt(doc.additional_discount_percentage):
		frappe.throw(
			_(
				"Additional discounts cannot be combined with an advance deduction. Discount the items instead."
			)
		)
	# With prices including VAT the deduction is entered with VAT too. Its net amount, which
	# ERPNext calculates, is what counts here and in the e-invoice.
	if any(
		tax.included_in_print_rate and tax.charge_type != "On Net Total" for tax in doc.get("taxes") or []
	):
		frappe.throw(
			_(
				"An advance can only be deducted on prices including VAT when the VAT row is calculated "
				"On Net Total."
			)
		)

	wanted: dict[tuple, float] = {}
	for row in doc.items:
		if not row.get("uae_advance_invoice"):
			continue
		if not doc.is_return and flt(row.net_amount) >= 0:
			frappe.throw(_("Row {0}: an advance deduction must have a negative rate.").format(row.idx))
		check_advance_invoice(doc, row)
		key = (row.uae_advance_invoice, row.item_tax_template or "")
		wanted[key] = wanted.get(key, 0) - flt(row.net_amount)
	if doc.is_return:
		return
	for (invoice, template), amount in wanted.items():
		available = balances(invoice, exclude=doc.name).get(template, 0)
		if amount > available + TOLERANCE:
			throw_over_deducted(invoice, template, available, amount, doc.currency)


def restore_links(doc):
	"""The link fields are no_copy, because Frappe's mapper fills an empty link with the
	source document (a credit note's rows would all "deduct" the original invoice). A
	credit note takes them from the rows it returns."""
	if not (doc.is_return and doc.return_against):
		return
	original = {
		row.name: row
		for row in frappe.get_all(
			"Sales Invoice Item",
			filters={"parent": doc.return_against},
			fields=["name", "uae_advance_invoice", "uae_advance_sales_order"],
		)
	}
	for row in doc.items:
		source = original.get(row.get("sales_invoice_item")) or frappe._dict()
		row.uae_advance_invoice = source.uae_advance_invoice
		row.uae_advance_sales_order = source.uae_advance_sales_order


def mark_advance_rows(doc):
	"""A line with the advance item is an advance, unless it deducts one."""
	config = company_config(doc.company)
	for row in doc.get("items") or []:
		if row.get("uae_advance_invoice") or not (config and config.advance_item):
			row.uae_is_advance = 0 if row.get("uae_advance_invoice") else row.get("uae_is_advance")
			continue
		row.uae_is_advance = int(row.item_code == config.advance_item)
		if not row.uae_is_advance:
			row.uae_advance_sales_order = None  # set by the mapper on ordinary rows
		if row.uae_is_advance and config.advance_account:
			# Never income: the supply has not been made yet.
			if frappe.get_cached_value("Account", row.income_account, "root_type") != "Liability":
				row.income_account = config.advance_account


def check_advance_invoice(doc, row):
	advance = frappe.db.get_value(
		"Sales Invoice",
		row.uae_advance_invoice,
		["docstatus", "is_return", "company", "customer", "currency", "conversion_rate"],
		as_dict=True,
	)
	link = get_link_to_form("Sales Invoice", row.uae_advance_invoice)
	if not advance or advance.docstatus != 1 or advance.is_return:
		frappe.throw(_("Row {0}: {1} is not a submitted advance invoice.").format(row.idx, link))
	for field, label in (("company", _("company")), ("customer", _("customer")), ("currency", _("currency"))):
		if advance[field] != doc.get(field):
			frappe.throw(
				_("Row {0}: advance invoice {1} has a different {2} ({3}).").format(
					row.idx, link, label, advance[field]
				)
			)
	accounts = {r.income_account for r in _advance_rows(row.uae_advance_invoice)}
	if accounts and row.income_account not in accounts:
		row.income_account = sorted(accounts)[0]  # clear the account the advance was posted to
	if flt(advance.conversion_rate, 6) != flt(doc.conversion_rate, 6) and not doc.is_return:
		frappe.msgprint(
			_(
				"Advance invoice {0} used exchange rate {1}, this invoice uses {2}. The difference stays in "
				"{3} and needs a journal entry."
			).format(link, advance.conversion_rate, doc.conversion_rate, row.income_account),
			indicator="orange",
			title=_("Exchange rate difference"),
		)


def throw_over_deducted(invoice, template, available, amount, currency):
	frappe.throw(
		_("Advance invoice {0} has {1} {2} left to deduct{3}, not {4}.").format(
			get_link_to_form("Sales Invoice", invoice),
			currency,
			frappe.bold(f"{max(available, 0):,.2f}"),
			f" ({template})" if template else "",
			f"{amount:,.2f}",
		),
		title=_("Advance already used"),
	)


def lock_advances(doc, method=None):
	"""before_submit and before_cancel: two final invoices must not use one balance twice."""
	for invoice in sorted(touched_advances(doc)):
		frappe.db.get_value("Sales Invoice", invoice, "name", for_update=True)


def check_balances(doc, method=None):
	"""on_submit and on_cancel, with this document's rows already counted. Covers every way
	to overdraw: deducting twice, crediting an advance that was used, or cancelling the
	credit note that had released it."""
	for invoice in touched_advances(doc):
		for template, left in balances(invoice, lock=True).items():
			if left < -TOLERANCE:
				frappe.throw(
					_(
						"This would deduct {0} {1} more than advance invoice {2} was issued for{3}. "
						"Check the invoices that already use it."
					).format(
						doc.currency,
						frappe.bold(f"{-left:,.2f}"),
						get_link_to_form("Sales Invoice", invoice),
						f" ({template})" if template else "",
					),
					title=_("Advance already used"),
				)


def touched_advances(doc) -> set[str]:
	touched = {row.uae_advance_invoice for row in doc.items if row.get("uae_advance_invoice")}
	if doc.is_return and doc.return_against and any(row.get("uae_is_advance") for row in doc.items):
		touched.add(doc.return_against)
	return touched


# Advance invoice from a Sales Order -------------------------------------------------


@frappe.whitelist()
def make_advance_invoice(sales_order: str, percent: float) -> dict:
	"""A draft (unsaved) advance invoice for part of a Sales Order: one line per VAT
	treatment, so the final invoice can deduct each from the matching items."""
	order = frappe.get_doc("Sales Order", sales_order)
	order.check_permission("read")
	frappe.has_permission("Sales Invoice", "create", throw=True)
	percent = flt(percent)
	if order.docstatus != 1:
		frappe.throw(_("Submit the Sales Order first."))
	if not 0 < percent <= 100:
		frappe.throw(_("Enter a percentage between 0 and 100."))
	config = company_config(order.company)
	if not config or not config.advance_item:
		frappe.throw(_("Set up customer advances for {0} in {1} first.").format(order.company, SETTINGS))

	already = _advanced_on_order(order.name)
	if already + flt(order.net_total) * percent / 100 > flt(order.net_total) + 0.01:
		frappe.throw(
			_(
				"Advances of {0} {1} were already invoiced for this order; {2}% more exceeds its total."
			).format(order.currency, f"{already:,.2f}", percent)
		)

	groups: dict[str, float] = {}
	for row in order.items:
		groups[row.item_tax_template or ""] = groups.get(row.item_tax_template or "", 0) + flt(row.net_amount)

	invoice = frappe.new_doc("Sales Invoice")
	invoice.update(
		{
			"company": order.company,
			"customer": order.customer,
			"currency": order.currency,
			"conversion_rate": order.conversion_rate,
			"selling_price_list": order.selling_price_list,
			"customer_address": order.customer_address,
			"shipping_address_name": order.shipping_address_name,
			"company_address": order.company_address,
			"taxes_and_charges": order.taxes_and_charges,
			"po_no": order.po_no,
			"ignore_pricing_rule": 1,
		}
	)
	for template, net in groups.items():
		amount = flt(net * percent / 100, 2)
		if not amount:
			continue
		invoice.append(
			"items",
			{
				"item_code": config.advance_item,
				"qty": 1,
				"rate": amount,
				"price_list_rate": amount,
				"item_tax_template": template or None,
				"income_account": config.advance_account,
				"description": _("Advance payment of {0}% on order {1}").format(f"{percent:g}", order.name),
				"uae_is_advance": 1,
				"uae_advance_sales_order": order.name,
			},
		)
	invoice.run_method("set_missing_values")
	if not invoice.get("taxes"):
		invoice.set_taxes()
	for tax in invoice.get("taxes") or []:
		tax.included_in_print_rate = 0  # the amounts above are net, also when the order's prices are not
	invoice.run_method("calculate_taxes_and_totals")
	return invoice.as_dict()


def _advanced_on_order(sales_order: str) -> float:
	"""Net advances invoiced for an order, less their credit notes (which copy the field)."""
	return flt(
		frappe.db.sql(
			"""select sum(item.net_amount) from `tabSales Invoice Item` item
			inner join `tabSales Invoice` si on si.name = item.parent
			where si.docstatus = 1 and item.uae_is_advance = 1 and item.uae_advance_sales_order = %s""",
			sales_order,
		)[0][0]
	)


# Setup ------------------------------------------------------------------------------


@frappe.whitelist(methods=["POST"])
def setup_advances(company: str) -> dict:
	"""Create the liability account and the advance item for a company, and switch the
	feature on. Safe to run again; anything already chosen in the settings is kept."""
	from uae_einvoice.einvoice.api import require_manager

	require_manager()
	settings = frappe.get_doc(SETTINGS)
	config = next((r for r in settings.companies if r.company == company), None)
	if not config:
		frappe.throw(_("Add {0} to the companies table and save first.").format(frappe.bold(company)))

	config.advance_account = config.advance_account or _ensure_account(company)
	config.advance_item = config.advance_item or _ensure_item()
	_link_item(config.advance_item, company, config.advance_account)

	if not frappe.db.get_single_value("Selling Settings", "allow_negative_rates_for_items"):
		selling = frappe.get_doc("Selling Settings")
		selling.allow_negative_rates_for_items = 1
		selling.flags.ignore_permissions = True
		selling.save()
		settings.restrict_negative_rates = 1
	settings.flags.ignore_permissions = True
	settings.save()
	return {"item": config.advance_item, "account": config.advance_account}


def _ensure_account(company: str) -> str:
	existing = frappe.db.get_value(
		"Account",
		{"company": company, "account_name": ADVANCE_ACCOUNT, "root_type": "Liability", "is_group": 0},
	)
	if existing:
		return existing
	groups = {"company": company, "root_type": "Liability", "is_group": 1}
	parent = frappe.db.get_value("Account", {**groups, "account_name": ["like", "Current Liabilit%"]}) or (
		frappe.db.get_value("Account", groups, "name", order_by="lft desc")
	)
	account = frappe.get_doc(
		{
			"doctype": "Account",
			"account_name": ADVANCE_ACCOUNT,
			"company": company,
			"parent_account": parent,
		}
	)
	return account.insert(ignore_permissions=True).name


def _ensure_item() -> str:
	if frappe.db.exists("Item", ADVANCE_ITEM):
		return ADVANCE_ITEM
	group = "Services" if frappe.db.exists("Item Group", {"name": "Services", "is_group": 0}) else None
	item = frappe.get_doc(
		{
			"doctype": "Item",
			"item_code": ADVANCE_ITEM,
			"item_name": ADVANCE_ITEM,
			"description": _("Advance payment received from the customer"),
			"item_group": group or get_root_of("Item Group"),
			"stock_uom": "Nos",
			"is_stock_item": 0,
			"is_sales_item": 1,
			"is_purchase_item": 0,
		}
	)
	return item.insert(ignore_permissions=True).name


def _link_item(item_code: str, company: str, account: str):
	"""Company defaults, and every VAT template of the company: ERPNext only lets a line use
	templates that are listed on its item. Standard rate comes first, so it is the default."""
	item = frappe.get_doc("Item", item_code)
	if not any(row.company == company for row in item.get("item_defaults") or []):
		item.append("item_defaults", {"company": company, "income_account": account})
	templates = frappe.get_all(
		"Item Tax Template",
		filters={"company": company, "disabled": 0, "uae_vat_category": ["in", ADVANCE_CATEGORIES]},
		fields=["name", "uae_vat_category"],
	)
	listed = {row.item_tax_template for row in item.get("taxes") or []}
	for template in sorted(templates, key=lambda t: ADVANCE_CATEGORIES.index(t.uae_vat_category)):
		if template.name not in listed:
			item.append("taxes", {"item_tax_template": template.name})
	item.flags.ignore_permissions = True
	item.save()
