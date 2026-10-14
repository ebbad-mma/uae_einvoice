"""Human-readable rendering of a stored e-invoice (sent or received).

Rendered from the XML kept on the UAE E-Invoice Log, not from the ERPNext document, so
it shows exactly what was exchanged (MoF guidelines 5.4: records must be reproducible
in a complete and readable form). Layout follows the sample in guidelines 12.1.

Received XML is third-party input, so the template runs in its own Jinja environment
with autoescaping on, whatever Frappe's own settings are.
"""

from __future__ import annotations

import json
from pathlib import Path

import frappe
from frappe import _
from jinja2 import Environment, FileSystemLoader, select_autoescape
from markupsafe import Markup

from uae_einvoice import codelists
from uae_einvoice.einvoice.model import CUSTOMIZATION_ID, PROFILE_ID
from uae_einvoice.einvoice.parser import ParseError, parse

LOG = "UAE E-Invoice Log"
TEMPLATES = Path(__file__).parent.parent / "templates" / "einvoice"

# MoF guidelines 10.1 categories.
TYPE_TITLES = {
	"380": "Tax Invoice",
	"480": "Commercial Invoice",
	"381": "Tax Credit Note",
	"81": "Credit Note",
}
LEGAL_TYPES = {"TL": "Trade licence", "EID": "Emirates ID", "PAS": "Passport", "CD": "Cabinet Decision"}
EMIRATES = {
	"AUH": "Abu Dhabi",
	"DXB": "Dubai",
	"SHJ": "Sharjah",
	"UAQ": "Umm Al Quwain",
	"FUJ": "Fujairah",
	"AJM": "Ajman",
	"RAK": "Ras Al Khaimah",
}
FLAG_NAMES = (
	"Free zone",
	"Deemed supply",
	"Margin scheme",
	"Summary invoice",
	"Continuous supply",
	"Disclosed agent billing",
	"Supply through e-commerce",
	"Export",
)

_env = Environment(
	loader=FileSystemLoader(str(TEMPLATES)),
	autoescape=select_autoescape(default=True, default_for_string=True),
	trim_blocks=True,
	lstrip_blocks=True,
)


def _label(codelist: str, code: str | None) -> str:
	if not code:
		return ""
	try:
		return codelists.load(codelist).get(code, "")
	except codelists.CodeListError:
		return ""


def _money(value) -> str:
	return "" if value is None else f"{value:,.2f}"


def _number(value) -> str:
	if value is None:
		return ""
	text = format(value.normalize(), "f")
	return text


def render_einvoice(log_name: str) -> Markup:
	"""Jinja method for the "UAE E-Invoice" print format."""
	log = frappe.get_doc(LOG, log_name)
	log.check_permission("read")
	if not log.xml_file:
		return Markup("<p>{}</p>").format(_("No XML has been stored for this log yet."))
	file = frappe.get_doc("File", {"file_url": log.xml_file, "attached_to_name": log.name})
	content = file.get_content()
	xml = content if isinstance(content, bytes) else content.encode("utf-8")
	try:
		inv = parse(xml)
	except ParseError as e:
		return Markup("<p>{}</p>").format(_("The stored XML cannot be read: {0}").format(e))

	report = json.loads(log.validation_report or "{}")
	flags = inv.transaction_flags or ""
	context = {
		"log": log,
		"inv": inv,
		"title": TYPE_TITLES.get(inv.type_code, "E-Invoice"),
		"is_credit_note": inv.is_credit_note,
		"direction": _("Sent") if log.direction == "Outbound" else _("Received"),
		"active_flags": [name for name, bit in zip(FLAG_NAMES, flags, strict=False) if bit == "1"],
		"customization_id": CUSTOMIZATION_ID,
		"profile_id": PROFILE_ID,
		"validation_passed": bool(log.validation_passed),
		"validation_rules": sorted(
			{f.get("rule_id") for f in report.get("findings", []) if f.get("severity") in ("fatal", "error")}
		),
		"credit_reason": _label("CreditReason", inv.credit_reason_code),
		"frequency": _label("FreqBilling", inv.billing_frequency),
		"category": lambda code: _label("Aligned-TaxCategoryCodes", code),
		"unit": lambda code: _label("UNECERec20", code),
		"payment_means": lambda code: _label("UNCL4461", code),
		"country": lambda code: _label("ISO3166", code),
		"emirate": lambda code: EMIRATES.get(code, code),
		"legal_type": lambda code: LEGAL_TYPES.get(code, code),
		"money": _money,
		"number": _number,
		"_": _,
	}
	return Markup(_env.get_template("einvoice.html").render(**context))
