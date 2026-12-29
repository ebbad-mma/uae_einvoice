import frappe
from frappe import _

from uae_einvoice.einvoice import readiness


def execute(filters=None):
	filters = frappe._dict(filters or {})
	if not filters.company:
		return columns(), []
	frappe.has_permission("Company", "read", doc=filters.company, throw=True)
	findings = readiness.check(filters.company, filters.months or 12, filters.invoices or 0)
	return columns(), findings, None, None, readiness.summary(findings)


def columns():
	return [
		{"fieldname": "severity", "label": _("Result"), "fieldtype": "Data", "width": 100},
		{"fieldname": "area", "label": _("Area"), "fieldtype": "Data", "width": 110},
		{"fieldname": "doctype", "label": _("Type"), "fieldtype": "Data", "width": 150},
		{
			"fieldname": "record",
			"label": _("Record"),
			"fieldtype": "Dynamic Link",
			"options": "doctype",
			"width": 220,
		},
		{"fieldname": "problem", "label": _("What to Do"), "fieldtype": "Data", "width": 650},
	]
