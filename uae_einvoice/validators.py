"""Identifier format checks taken from the PINT AE Schematron."""

from __future__ import annotations

import re

import frappe
from frappe import _

# ibr-132-ae: 15 digits, starts with 1, ends with 03.
TRN_RE = re.compile(r"^1\d{12}03$")
# ibr-148-ae: 10 digits starting with 1.
TIN_RE = re.compile(r"^1\d{9}$")
# Peppol participant IDs under scheme 0235: 10 digits (a TIN, or a predefined 99... ID).
ENDPOINT_0235_RE = re.compile(r"^\d{10}$")


def is_valid_trn(value: str | None) -> bool:
	return bool(value) and bool(TRN_RE.match(value.strip()))


def is_valid_tin(value: str | None) -> bool:
	return bool(value) and bool(TIN_RE.match(value.strip()))


def tin_from_trn(trn: str) -> str:
	"""MoF: the TIN is the first 10 digits of the TRN."""
	return trn.strip()[:10]


# doc_events ---------------------------------------------------------------------


def validate_company(doc, method=None):
	"""A UAE company's Tax ID is its TRN, so a wrong format is an error."""
	if doc.country != "United Arab Emirates":
		return
	if doc.tax_id and not is_valid_trn(doc.tax_id):
		frappe.throw(
			_(
				"Tax ID {0} is not a valid UAE VAT TRN: it must be 15 digits, start with 1 and end with 03. "
				"Do not enter a Corporate Tax number here. If the company is not registered for VAT, "
				"leave Tax ID empty and enter the 10-digit TIN in UAE TIN."
			).format(frappe.bold(doc.tax_id))
		)
	_check_tin(doc)
	_check_legal_registration(doc)


def validate_party(doc, method=None):
	"""Customer and Supplier. Their Tax ID may be a foreign VAT number, so a value that
	looks like a UAE TRN (15 digits) but fails the format only produces a warning. The
	hard check happens when an invoice is mapped and the party's address is in the UAE."""
	if doc.tax_id and doc.tax_id.strip().isdigit() and len(doc.tax_id.strip()) == 15:
		if not is_valid_trn(doc.tax_id):
			frappe.msgprint(
				_(
					"Tax ID {0} looks like a UAE TRN but is not valid: it must start with 1 and end with 03."
				).format(frappe.bold(doc.tax_id)),
				indicator="orange",
				alert=True,
			)
	_check_tin(doc)
	if doc.get("uae_peppol_endpoint") and (doc.get("uae_peppol_scheme") or "0235") == "0235":
		if not ENDPOINT_0235_RE.match(doc.uae_peppol_endpoint.strip()):
			frappe.throw(_("Peppol Endpoint ID for scheme 0235 must be 10 digits."))
	if doc.doctype == "Customer":
		_check_legal_registration(doc)


def _check_tin(doc):
	if doc.get("uae_tin") and not is_valid_tin(doc.uae_tin):
		frappe.throw(_("UAE TIN must be 10 digits starting with 1."))


def _check_legal_registration(doc):
	if doc.get("uae_legal_reg_type") and not doc.get("uae_legal_reg_id"):
		frappe.throw(_("Enter the Legal Registration Number for the selected registration type."))
