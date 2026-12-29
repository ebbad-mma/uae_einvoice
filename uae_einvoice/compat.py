"""Differences between Frappe/ERPNext v15 and v16, kept in one place.

Everything else in the app calls these helpers instead of checking versions itself.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import cache

import frappe


@cache
def frappe_major() -> int:
	return int(frappe.__version__.split(".")[0])


@cache
def erpnext_major() -> int:
	import erpnext

	return int(erpnext.__version__.split(".")[0])


def get_test_case_class():
	"""Base class for tests that need a site and database.

	v16 has frappe.tests.IntegrationTestCase. v15 only has FrappeTestCase.
	"""
	try:
		from frappe.tests import IntegrationTestCase

		return IntegrationTestCase
	except ImportError:
		from frappe.tests.utils import FrappeTestCase

		return FrappeTestCase


@dataclass(frozen=True)
class LineTax:
	"""Tax computed by ERPNext for one invoice item row and one tax row.

	ERPNext v15 and v16 store this in different currencies, so both are carried.
	The one the version does not store is derived with ``doc.conversion_rate``.
	"""

	item_row: str  # Sales Invoice Item name
	tax_row: str  # Sales Taxes and Charges name
	rate: float
	amount: float  # document currency
	base_amount: float  # company currency


def item_wise_tax(doc) -> list[LineTax]:
	"""Per-item, per-tax-row tax for a Sales/Purchase Invoice.

	v16: child table ``item_wise_tax_details`` (doctype "Item Wise Tax Detail").
	``amount`` there is in **company currency**, already signed for "Deduct" rows,
	and error-diffused so the rows of one tax add up exactly to that tax's
	``base_tax_amount_after_discount_amount``.

	v15: JSON text ``item_wise_tax_detail`` on each tax row, keyed by item_code
	(or item_name), value ``[rate, amount]`` in **company currency** (ERPNext
	multiplies by the conversion rate in ``set_item_wise_tax``). Rows of the
	same item are summed under one key, so the amount is split back between those
	rows in proportion to their net_amount.
	"""
	if doc.meta.has_field("item_wise_tax_details"):
		return _item_wise_tax_v16(doc)
	return _item_wise_tax_v15(doc)


def _item_wise_tax_v16(doc) -> list[LineTax]:
	conversion_rate = float(doc.conversion_rate or 1)
	return [
		LineTax(
			item_row=d.item_row,
			tax_row=d.tax_row,
			rate=float(d.rate or 0),
			amount=float(d.amount or 0) / conversion_rate,
			base_amount=float(d.amount or 0),
		)
		for d in doc.get("item_wise_tax_details") or []
	]


def _row_rate(item, tax, rate) -> float:
	"""v15 keeps one rate per item code. Rows of the same item can have different Item Tax
	Templates, so read each row's own rate, as ERPNext does when it calculates the tax."""
	overrides = json.loads(item.get("item_tax_rate") or "{}")
	return float(overrides.get(tax.get("account_head"), tax.get("rate") or rate) or 0)


def _item_wise_tax_v15(doc) -> list[LineTax]:
	conversion_rate = float(doc.conversion_rate or 1)
	rows_by_key: dict[str, list] = {}
	for item in doc.get("items") or []:
		rows_by_key.setdefault(item.item_code or item.item_name, []).append(item)

	result = []
	for tax in doc.get("taxes") or []:
		detail = json.loads(tax.item_wise_tax_detail or "{}")
		for key, value in detail.items():
			rate, amount = (list(value) + [0, 0])[:2] if isinstance(value, list) else (value, 0)
			items = rows_by_key.get(key) or []
			rates = [_row_rate(item, tax, rate) for item in items]
			weights = [float(i.net_amount or 0) * r for i, r in zip(items, rates, strict=True)]
			if not sum(weights):
				weights = [float(i.net_amount or 0) for i in items]
			total = sum(weights)
			for item, rate, weight in zip(items, rates, weights, strict=True):
				share = weight / total if total else 1 / len(items)
				line_amount = float(amount or 0) * share
				result.append(
					LineTax(
						item_row=item.name,
						tax_row=tax.name,
						rate=float(rate or 0),
						amount=line_amount / conversion_rate,
						base_amount=line_amount,
					)
				)
	return result
