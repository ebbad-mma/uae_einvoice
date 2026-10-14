"""Serializer fidelity: rebuild official PINT AE 1.0.4 examples from the model and compare.

Pure unit tests: no site needed.
"""

import unittest
from datetime import date, time
from decimal import Decimal as D
from pathlib import Path

from uae_einvoice.einvoice.model import (
	Address,
	Contact,
	Delivery,
	EInvoice,
	Line,
	Party,
	PaymentMeans,
	PrecedingInvoice,
	TaxCategory,
	TaxSubtotal,
	Totals,
)
from uae_einvoice.einvoice.serializer import fmt_decimal, fmt_time, to_xml
from uae_einvoice.einvoice.validation import validate
from uae_einvoice.tests.xmlcompare import diff

EXAMPLES = Path(__file__).parents[2] / "docs" / "specs" / "pint-ae"
S5 = TaxCategory("S", D(5))
Z0 = TaxCategory("Z", D(0))


def mandatory_fields_invoice() -> EInvoice:
	"""'Standard invoice Mandatory fields.xml', field by field."""
	return EInvoice(
		type_code="380",
		number="AE001-Test",
		uuid="4b6000ca-0128-4bdc-99a6-406f2909247f",
		issue_date=date(2025, 1, 30),
		due_date=date(2025, 2, 6),
		currency="AED",
		transaction_flags="00000000",
		seller=Party(
			name="Supplier Legal Name",
			endpoint_id="1357902468",
			address=Address("Street Name", "City Name", "DXB", "AE"),
			vat_id="135790246801003",
			legal_id="112345678900003",
			legal_id_type="TL",
			legal_authority="Trade License issuing Authority",
		),
		buyer=Party(
			name="Buyer Legal Name",
			endpoint_id="1345678901",
			address=Address("Street Name", "CityName", "AUH", "AE"),
			vat_id="134567890123003",
			legal_id="112345679000001",
			legal_id_type="TL",
			legal_authority="Trade License issuing Authority",
		),
		payment_means=[PaymentMeans("55", name="Debit Card")],
		tax_amount=D(50),
		subtotals=[TaxSubtotal(D(1000), D(50), S5)],
		totals=Totals(line_extension=D(1000), tax_exclusive=D(1000), tax_inclusive=D(1050), payable=D(1050)),
		lines=[
			Line(
				id="1",
				quantity=D(100),
				unit_code="H87",
				net_amount=D(1000),
				name="Item Name",
				description="Item Description",
				category=S5,
				net_price=D(10),
				gross_price=D(10),
				price_discount=D(0),
				amount_aed=D(1050),
				vat_aed=D(50),
				item_type="G",
				hs_code="aaa",
			)
		],
	)


def exports_invoice() -> EInvoice:
	"""'Exports.xml' (USD, zero rated, foreign buyer endpoint), with our AED decisions applied."""
	rate = D("3.67285")
	return EInvoice(
		type_code="380",
		number="AE-001-Exports-TEST",
		uuid="42fd81e6-27cd-422e-b93e-760f6c47c82d",
		issue_date=date(2025, 2, 7),
		issue_time=time(17, 31),
		due_date=date(2025, 2, 22),
		note="Tax invoice",
		vat_point_date=date(2025, 1, 31),
		currency="USD",
		tax_currency="AED",
		exchange_rate=rate,
		transaction_flags="00000001",
		order_reference="EXP-09",
		sales_order_reference="EC-24-25-1001",
		customs_reference="EXP010101234",
		total_incl_vat_aed=D("913621.44"),
		seller=Party(
			name="Supplier Legal Name",
			endpoint_id="1987654321",
			address=Address("Street Name", "Dubai", "DXB", "AE"),
			vat_id="132654987101003",
			legal_id="112345678900003",
			legal_id_type="TL",
			legal_authority="Trade License issuing Authority",
			contact=Contact("Contact Name", "Contact Number", "Email Address"),
		),
		buyer=Party(
			name="Export company",
			endpoint_id="51824753556",
			endpoint_scheme="0151",
			address=Address(
				"Street Name", "Perth", "WA", "AU", line2="Additional Street Name", postal_zone="Postal code"
			),
			legal_id="CN0102000001123",
			contact=Contact("Contact Name", email="Email Address"),
		),
		delivery=Delivery(address=Address("mm", "333", "333", "US"), incoterms="CIF"),
		payment_means=[PaymentMeans("1", name="Instrument Not Defined")],
		payment_terms_note="within 1 month",
		tax_amount=D(0),
		tax_amount_aed=D(0),
		subtotals=[TaxSubtotal(D(248750), D(0), Z0)],
		totals=Totals(
			line_extension=D(248750), tax_exclusive=D(248750), tax_inclusive=D(248750), payable=D(248750)
		),
		lines=[
			Line(
				id="1",
				quantity=D(5000),
				unit_code="H87",
				net_amount=D(248750),
				name="Item Name",
				description="Item Description",
				category=Z0,
				net_price=D("49.75"),
				gross_price=D(50),
				price_discount=D("0.25"),
				amount_aed=D("913621.44"),  # Q-5: AED, = 248750 x 3.67285
				vat_aed=D(0),
				item_type="G",
				hs_code="22334455",
				batch_number="Lot 1",
			)
		],
	)


@unittest.skipUnless(
	EXAMPLES.exists(), "PINT AE examples not downloaded: run scripts/fetch-specs.sh (docs/specs/VERSIONS.md)"
)
class TestSerializer(unittest.TestCase):
	def assert_valid(self, xml: bytes):
		report = validate(xml)
		self.assertTrue(report.passed, [f"{f.rule_id}: {f.message}" for f in report.errors])

	def test_mandatory_fields_example_matches(self):
		expected = (EXAMPLES / "trn-invoice/example/Standard invoice Mandatory fields.xml").read_bytes()
		actual = to_xml(mandatory_fields_invoice())
		self.assert_valid(actual)
		# Card details are not part of the model (IBG-18, not used in v1).
		self.assertEqual(diff(expected, actual, drop_from_expected=("//cac:CardAccount",)), [])

	def test_exports_example_differs_only_where_decided(self):
		expected = (EXAMPLES / "trn-invoice/example/Exports.xml").read_bytes()
		actual = to_xml(exports_invoice())
		self.assert_valid(actual)
		not_in_model = (
			"//cac:PartyName",  # IBT-028 / IBT-045 trading names: not used in v1
			"//cbc:CompanyLegalForm",  # IBT-033: not used in v1
			"//cac:InvoiceLine/cac:TaxTotal",  # not in the PINT AE syntax binding
		)
		differences = diff(expected, actual, drop_from_expected=not_in_model)
		self.assertEqual(
			differences,
			[
				# spec_conflicts.md 2: BTAE-20 is a plain number per its definition
				"/Invoice/AdditionalDocumentReference/DocumentDescription: text 'AED 913621.44' vs '913621.44'",
				# syntax binding says schemeID "incoterms"
				"/Invoice/Delivery/DeliveryTerms/ID: attributes {'schemeID': 'Incoterms'} vs {'schemeID': 'incoterms'}",
				# HS list version is not modelled
				"/Invoice/InvoiceLine/Item/CommodityClassification/ItemClassificationCode: attributes "
				"{'listID': 'HS', 'listVersionID': Decimal('1.0')} vs {'listID': 'HS'}",
				# spec_conflicts.md 1: BTAE-10 / BTAE-08 in AED, not USD
				"/Invoice/InvoiceLine/ItemPriceExtension/Amount: text '248750' vs '913621.44'",
				"/Invoice/InvoiceLine/ItemPriceExtension/Amount: attributes {'currencyID': 'USD'} vs {'currencyID': 'AED'}",
				"/Invoice/InvoiceLine/ItemPriceExtension/TaxTotal/TaxAmount: attributes {'currencyID': 'USD'} vs {'currencyID': 'AED'}",
			],
		)

	def test_credit_note_order_and_validity(self):
		inv = mandatory_fields_invoice()
		inv.type_code = "381"
		inv.number = "AE001-CN"
		inv.credit_reason_code = "DL8.61.1.D"
		inv.preceding_invoices = [PrecedingInvoice("AE001-Test", date(2025, 1, 30))]
		inv.due_date = None
		inv.payment_means = []
		xml = to_xml(inv)
		self.assert_valid(xml)
		self.assertIn(b"<CreditNote", xml)
		self.assertIn(b"<cbc:CreditedQuantity", xml)
		self.assertIn(b"<cbc:ResponseCode>DL8.61.1.D</cbc:ResponseCode>", xml)

	def test_credit_note_without_reason_is_rejected_by_validator(self):
		inv = mandatory_fields_invoice()
		inv.type_code = "381"
		inv.preceding_invoices = [PrecedingInvoice("AE001-Test")]
		report = validate(to_xml(inv))
		self.assertIn("ibr-158-ae", {f.rule_id for f in report.errors})

	def test_formatting(self):
		self.assertEqual(fmt_decimal(D("5.000")), "5")
		self.assertEqual(fmt_decimal(D("3.672850000"), 6), "3.67285")
		self.assertEqual(fmt_decimal(D("1E+3")), "1000")
		self.assertEqual(fmt_time(time(9, 5, 7, 123)), "09:05:07+04:00")
