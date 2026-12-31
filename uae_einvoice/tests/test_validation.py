import unittest
from pathlib import Path

from uae_einvoice.einvoice.validation import validate

GOLDEN = Path(__file__).parent / "golden" / "standard_rated_discounts.xml"


class TestReceivedFiles(unittest.TestCase):
	"""Files as other software writes them, and files meant to do harm."""

	def setUp(self):
		text = GOLDEN.read_text(encoding="utf-8")
		for placeholder, value in {
			"{DOCUMENT_NUMBER}": "INV-1",
			"{UUID}": "6f1c1d3e-9a55-4c0e-8a0f-2f6f0a4b7c11",
			"{ISSUE_DATE}": "2027-07-01",
			"{DUE_DATE}": "2027-07-31",
		}.items():
			text = text.replace(placeholder, value)
		self.text = text.replace("UAE Test Trading LLC", "Café Trading LLC")

	def test_encodings(self):
		self.assertTrue(validate(self.text.encode()).passed)
		self.assertTrue(validate(self.text.encode("utf-8-sig")).passed)
		for encoding in ("UTF-16", "ISO-8859-1"):
			xml = f'<?xml version="1.0" encoding="{encoding}"?>{self.text}'.encode(encoding)
			self.assertTrue(validate(xml).passed, encoding)

	def test_mistakes_are_still_found_with_a_byte_order_mark(self):
		xml = self.text.replace("2027-07-31", "2027-07-31x").encode("utf-8-sig")
		self.assertFalse(validate(xml).passed)

	def test_doctype_is_refused(self):
		for doctype in (
			'<!DOCTYPE Invoice SYSTEM "http://127.0.0.1:9/x.dtd">',
			'<!DOCTYPE Invoice [<!ENTITY x SYSTEM "file:///etc/hostname">]>',
		):
			report = validate((doctype + self.text).encode())
			self.assertEqual([f.rule_id for f in report.findings], ["xml-doctype"])

	def test_not_xml(self):
		for content in (b"", b"%PDF-1.4", b"\x00\x01", b"<Invoice>"):
			self.assertFalse(validate(content).passed)

	def test_missing_amount_that_stops_the_official_rules(self):
		xml = self.text.replace('<cbc:TaxableAmount currencyID="AED">468.00</cbc:TaxableAmount>', "")
		self.assertNotEqual(xml, self.text)
		report = validate(xml.encode())
		self.assertFalse(report.passed)
		self.assertIn("rules-stopped", [f.rule_id for f in report.findings])
