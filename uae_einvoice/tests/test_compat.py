"""Item-wise tax extraction for both ERPNext storage formats, on in-memory documents."""

import json
import unittest

import frappe

from uae_einvoice.compat import item_wise_tax


class _Meta:
	def __init__(self, fields):
		self.fields = set(fields)

	def has_field(self, fieldname):
		return fieldname in self.fields


def make_doc(conversion_rate, items, taxes, item_wise_tax_details=None):
	doc = frappe._dict(
		conversion_rate=conversion_rate,
		items=[frappe._dict(i) for i in items],
		taxes=[frappe._dict(t) for t in taxes],
	)
	if item_wise_tax_details is not None:
		doc.item_wise_tax_details = [frappe._dict(d) for d in item_wise_tax_details]
		doc.meta = _Meta({"item_wise_tax_details"})
	else:
		doc.meta = _Meta(set())
	return doc


class TestItemWiseTax(unittest.TestCase):
	def test_v16_amount_is_company_currency(self):
		doc = make_doc(
			3.6725,
			items=[{"name": "row1", "item_code": "A", "net_amount": 100}],
			taxes=[{"name": "tax1"}],
			item_wise_tax_details=[{"item_row": "row1", "tax_row": "tax1", "rate": 5, "amount": 18.36}],
		)
		[line] = item_wise_tax(doc)
		self.assertEqual(line.base_amount, 18.36)
		self.assertAlmostEqual(line.amount, 18.36 / 3.6725)

	def test_v15_amount_is_document_currency(self):
		doc = make_doc(
			3.6725,
			items=[{"name": "row1", "item_code": "A", "net_amount": 100}],
			taxes=[{"name": "tax1", "item_wise_tax_detail": json.dumps({"A": [5, 5.0]})}],
		)
		[line] = item_wise_tax(doc)
		self.assertEqual(line.amount, 5.0)
		self.assertAlmostEqual(line.base_amount, 5.0 * 3.6725)

	def test_v15_same_item_on_two_rows_is_split_by_net_amount(self):
		doc = make_doc(
			1,
			items=[
				{"name": "row1", "item_code": "A", "net_amount": 300},
				{"name": "row2", "item_code": "A", "net_amount": 100},
			],
			taxes=[{"name": "tax1", "item_wise_tax_detail": json.dumps({"A": [5, 20.0]})}],
		)
		amounts = {line.item_row: line.amount for line in item_wise_tax(doc)}
		self.assertEqual(amounts, {"row1": 15.0, "row2": 5.0})
