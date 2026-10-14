"""Code lists and every code value this app can emit. Pure unit tests."""

import json
import unittest
from pathlib import Path

from uae_einvoice import codelists
from uae_einvoice.uom_codes import STANDARD_UOM_CODES

FIXTURES = Path(__file__).parent.parent / "fixtures" / "custom_field.json"

# Custom field -> PINT AE code list its Select options must come from.
SELECT_CODELISTS = {
	"Item Tax Template-uae_vat_category": "Aligned-TaxCategoryCodes",
	"Sales Taxes and Charges Template-uae_default_vat_category": "Aligned-TaxCategoryCodes",
	"Item Tax Template-uae_exemption_reason_code": "Aligned-TaxExemptionCodes",
	"Item-uae_item_type": "ItemType",
	"Item-uae_rcm_goods_type": "GoodsType",
	"Mode of Payment-uae_payment_means_code": "UNCL4461",
	"Sales Invoice-uae_credit_reason": "CreditReason",
	"Sales Invoice-uae_billing_frequency": "FreqBilling",
}


def select_options(name: str) -> list[str]:
	field = next(f for f in json.loads(FIXTURES.read_text()) if f["name"] == name)
	return [o for o in field["options"].split("\n") if o]


class TestCodeLists(unittest.TestCase):
	def test_greek_nu_is_normalised(self):
		categories = codelists.load("Aligned-TaxCategoryCodes")
		self.assertIn("N", categories)
		self.assertNotIn("Ν", categories)
		self.assertEqual(set(categories), {"S", "E", "O", "AE", "Z", "N"})

	def test_every_list_is_ascii(self):
		for path in codelists.CODELIST_DIR.glob("*.gc"):
			for code in codelists.load(path.stem):
				self.assertTrue(code.isascii(), f"{path.stem}: {code!r}")

	def test_unnormalisable_code_raises(self):
		with self.assertRaises(codelists.CodeListError):
			codelists.normalise_code("é")

	def test_type_codes(self):
		self.assertEqual(set(codelists.load("UNCL1001-inv")), {"380", "480"})
		self.assertEqual(set(codelists.load("UNCL1001-cn")), {"381", "81"})

	def test_custom_field_select_options_are_valid_codes(self):
		for name, codelist in SELECT_CODELISTS.items():
			for option in select_options(name):
				self.assertTrue(codelists.is_valid(codelist, option), f"{name}: {option} not in {codelist}")

	def test_invoice_type_override_options(self):
		valid = set(codelists.load("UNCL1001-inv")) | set(codelists.load("UNCL1001-cn"))
		self.assertEqual(set(select_options("Sales Invoice-uae_invoice_type_override")), valid)

	def test_seeded_uom_codes_are_rec20(self):
		rec20 = codelists.load("UNECERec20")
		bad = {uom: code for uom, code in STANDARD_UOM_CODES.items() if code not in rec20}
		self.assertEqual(bad, {})

	def test_box_is_not_rec21(self):
		self.assertEqual(STANDARD_UOM_CODES["Box"], "XBX")
		self.assertNotIn("BX", codelists.load("UNECERec20"))
