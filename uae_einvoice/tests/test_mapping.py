"""ERPNext Sales Invoice -> PINT AE, end to end on real documents.

Each test builds real invoices on the bootstrapped UAE company, maps them, serializes
them and runs the full validator (UBL XSD + both PINT AE Schematrons). Scenario
numbers refer to docs/field_mapping.md section 14.
"""

import unittest
from decimal import Decimal as D

import frappe

from uae_einvoice.compat import get_test_case_class
from uae_einvoice.einvoice.mapping import (
	ENDPOINT_EXPORT,
	ENDPOINT_NOT_ONBOARDED,
	MappingError,
	NotApplicable,
	build,
	find_gtin,
	price_for_amount,
)
from uae_einvoice.einvoice.serializer import to_xml
from uae_einvoice.einvoice.validation import validate
from uae_einvoice.tests import golden
from uae_einvoice.tests import world as w

TestCase = get_test_case_class()
LATER = "Later phase (docs/field_mapping.md section 14)"


class MappingTestCase(TestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		w.setup_world()

	def assert_valid(self, inv, golden_name: str | None = None):
		xml = to_xml(inv)
		report = validate(xml)
		self.assertTrue(report.passed, [f"{f.rule_id}: {f.message}" for f in report.errors])
		if golden_name:
			difference = golden.check(golden_name, xml)
			self.assertIsNone(difference, f"\n{difference}")
		return report

	def assert_blocked(self, si, *fragments):
		with self.assertRaises(MappingError) as ctx:
			build(si)
		for fragment in fragments:
			self.assertIn(fragment, str(ctx.exception))


class TestTaxInvoices(MappingTestCase):
	def test_standard_rated_with_discounts(self):
		si = w.make_invoice(
			w.CUSTOMER_ONBOARDED,
			[(w.ITEM_GOODS, 3, 90, 100), (w.ITEM_SERVICE, 1, 250)],
			additional_discount_percentage=10,
			apply_discount_on="Net Total",
		)
		inv = build(si)
		self.assert_valid(inv, "standard_rated_discounts")
		self.assertEqual(inv.type_code, "380")
		self.assertEqual(inv.transaction_flags, "00000000")
		self.assertEqual(inv.totals.line_extension, D("520.00"))
		self.assertEqual(inv.totals.allowance_total, D("52.00"))
		self.assertEqual(inv.tax_amount, D("23.40"))
		self.assertEqual(inv.totals.payable, D(str(si.rounded_total)))
		goods = inv.lines[0]
		self.assertEqual((goods.gross_price, goods.price_discount, goods.net_price), (D(100), D(10), D(90)))
		self.assertEqual(goods.hs_code, w.HS_CODE)
		self.assertEqual(goods.description, "UAE Goods description")  # HTML stripped

	def test_multi_line_same_item_twice(self):
		"""v15 keys item-wise tax by item code; two rows of one item must split correctly."""
		si = w.make_invoice(
			w.CUSTOMER_ONBOARDED, [(w.ITEM_GOODS, 1, 100), (w.ITEM_GOODS, 2, 40), (w.ITEM_SERVICE, 5, 12.5)]
		)
		inv = build(si)
		self.assert_valid(inv, "multi_line_same_item")
		self.assertEqual([line.vat_aed for line in inv.lines][:2], [D("5.00"), D("4.00")])
		# 62.50 x 5% = 3.125: rounded with the site's rounding method, like ERPNext's own total.
		self.assertEqual(sum(line.vat_aed for line in inv.lines), D(str(si.base_total_taxes_and_charges)))

	def without_item(self, row, **values):
		"""A line typed by hand, as ERPNext allows."""
		return row.update(
			{
				"item_code": None,
				"item_name": "Consulting",
				"description": "Consulting",
				"income_account": frappe.db.get_value("Company", w.COMPANY, "default_income_account"),
				**values,
			}
		)

	def test_line_without_an_item(self):
		si = w.make_invoice(w.CUSTOMER_ONBOARDED, [(w.ITEM_SERVICE, 2, 50), (w.ITEM_GOODS, 1, 100)], submit=False)
		self.without_item(si.items[0])
		si.save()
		si.submit()
		inv = build(si)
		self.assert_valid(inv)
		self.assertEqual((inv.lines[0].name, inv.lines[0].seller_item_id), ("Consulting", None))
		self.assertEqual((inv.lines[0].net_amount, inv.tax_amount), (D("100.00"), D("10.00")))

	def test_missing_vat_category_is_one_error(self):
		"""Not followed by errors about a wrong rate and tax rounding, which are its result."""
		si = w.make_invoice(w.CUSTOMER_ONBOARDED, [(w.ITEM_SERVICE, 1, 100)], submit=False)
		si.taxes, si.taxes_and_charges, si.items[0].item_tax_template = [], None, None
		with self.assertRaises(MappingError) as ctx:
			build(si)
		self.assertEqual(str(ctx.exception).count("<li>"), 1, str(ctx.exception))
		self.assertIn("no UAE VAT category", str(ctx.exception))

	def test_price_reduction_with_quantity_zero(self):
		original = w.make_invoice(w.CUSTOMER_ONBOARDED, [(w.ITEM_SERVICE, 2, 100)])
		cn = w.make_return(original, submit=False)
		self.without_item(cn.items[0], qty=0, rate=20, price_list_rate=20, sales_invoice_item=None)
		cn.save()
		cn.submit()
		self.assertEqual(cn.net_total, -20)
		inv = build(cn)
		self.assert_valid(inv)
		self.assertEqual((inv.lines[0].quantity, inv.lines[0].net_amount), (D(1), D("20.00")))
		self.assertEqual(inv.tax_amount, D("1.00"))

	def test_zero_rated(self):
		inv = build(w.make_invoice(w.CUSTOMER_ONBOARDED, [("_UAE Item Z", 2, 500)]))
		self.assert_valid(inv, "zero_rated")
		self.assertEqual(inv.type_code, "380")
		self.assertEqual(
			[(s.category.code, s.category.percent, s.tax_amount) for s in inv.subtotals], [("Z", D(0), D(0))]
		)

	def test_standard_and_exempt_lines(self):
		inv = build(w.make_invoice(w.CUSTOMER_ONBOARDED, [(w.ITEM_SERVICE, 1, 100), ("_UAE Item E", 1, 300)]))
		self.assert_valid(inv, "standard_and_exempt")
		self.assertEqual(inv.type_code, "380")
		exempt = inv.lines[1]
		self.assertIsNone(exempt.vat_aed)  # ibr-163-ae
		self.assertEqual(exempt.category.exemption_reason_code, "DL8.46.1")

	def test_buyer_not_on_einvoicing(self):
		inv = build(w.make_invoice(w.CUSTOMER_NOT_ONBOARDED, [(w.ITEM_SERVICE, 1, 100)]))
		self.assert_valid(inv, "buyer_not_onboarded")
		self.assertEqual((inv.buyer.endpoint_scheme, inv.buyer.endpoint_id), ("0235", ENDPOINT_NOT_ONBOARDED))
		self.assertEqual(inv.buyer.identifier, "1005555555")


class TestCommercialInvoices(MappingTestCase):
	def test_exempt_and_out_of_scope_only_is_480(self):
		inv = build(w.make_invoice(w.CUSTOMER_ONBOARDED, [("_UAE Item E", 1, 300), ("_UAE Item O", 1, 50)]))
		self.assert_valid(inv, "commercial_480")
		self.assertEqual(inv.type_code, "480")

	def test_override_is_still_validated(self):
		si = w.make_invoice(w.CUSTOMER_ONBOARDED, [(w.ITEM_SERVICE, 1, 100)], uae_invoice_type_override="480")
		report = validate(to_xml(build(si)))
		self.assertIn("ibr-122-ae", {f.rule_id for f in report.errors})


class TestReverseCharge(MappingTestCase):
	def test_reverse_charge(self):
		inv = build(w.make_invoice(w.CUSTOMER_ONBOARDED, [(w.ITEM_RCM, 10, 1000)]))
		self.assert_valid(inv, "reverse_charge")
		line = inv.lines[0]
		self.assertEqual((line.category.code, line.category.percent, line.vat_aed), ("AE", D(5), D(0)))
		self.assertEqual(line.gtin, w.GTIN)
		self.assertIn("Electronic Devices", inv.note)

	def test_reverse_charge_without_gtin_is_blocked(self):
		si = w.make_invoice(w.CUSTOMER_ONBOARDED, [(w.ITEM_RCM_NO_GTIN, 1, 1000)])
		self.assert_blocked(si, "GTIN", w.ITEM_RCM_NO_GTIN)

	def test_gtin_without_a_barcode_type(self):
		"""The type is optional in ERPNext and is often left empty."""
		for code, kind, found in (
			("6291041500213", "", True),
			("6291041500213", None, True),
			("96385074", "", True),  # GTIN-8
			("6291041500214", "", False),  # wrong check digit
			("SHELF-0012", "", False),
			("6291041500213", "CODE-39", False),
			(w.GTIN, "EAN", True),
		):
			row = frappe._dict(barcode=code, barcode_type=kind)
			self.assertEqual(find_gtin([row]), code if found else None, (code, kind))


class TestExports(MappingTestCase):
	def test_export_in_usd(self):
		si = w.make_invoice(
			w.CUSTOMER_FOREIGN, [("_UAE Item Z", 5000, 49.75, 50)], currency="USD", conversion_rate=3.6725
		)
		inv = build(si)
		self.assert_valid(inv, "export_usd")
		self.assertEqual(inv.transaction_flags, "00000001")
		self.assertEqual((inv.buyer.endpoint_id, inv.tax_currency), (ENDPOINT_EXPORT, "AED"))
		self.assertEqual(inv.exchange_rate, D("3.672500"))
		self.assertEqual(inv.lines[0].amount_aed, D("913534.38"))  # 248750 x 3.6725, in AED (Q-5)
		self.assertEqual(inv.total_incl_vat_aed, D("913534.38"))
		self.assertEqual(inv.delivery.address.country, "AU")  # ibr-152-ae
		self.assertIn("Export: zero rated", inv.type_reason)

	def foreign_invoice(self, item="_UAE Item Z", submit=False, **values):
		return w.make_invoice(
			w.CUSTOMER_FOREIGN, [(item, 1, 100)], submit, currency="USD", conversion_rate=3.6725, **values
		)

	def assert_not_export(self, si, reason):
		si.tax_id = "51824753556"  # a foreign tax number; ibr-135-ae needs one here
		inv = build(si)
		self.assert_valid(inv)
		self.assertEqual(inv.transaction_flags, "00000000")
		self.assertEqual(inv.buyer.endpoint_id, ENDPOINT_NOT_ONBOARDED)
		self.assertIn(reason, inv.type_reason)

	def test_standard_rated_sale_to_foreign_customer_is_not_an_export(self):
		self.assert_not_export(self.foreign_invoice(w.ITEM_SERVICE), "no zero rated line")

	def test_delivery_in_the_uae_is_not_an_export(self):
		si = self.foreign_invoice()
		si.shipping_address_name = f"{w.COMPANY} Address-Billing"
		self.assert_not_export(si, "delivered in the UAE")

	def test_user_can_mark_not_an_export(self):
		self.assert_not_export(self.foreign_invoice(uae_not_export=1), "chosen on the invoice")

	def test_user_can_mark_an_export(self):
		inv = build(self.foreign_invoice(w.ITEM_SERVICE, uae_flag_export=1))
		self.assert_valid(inv)
		self.assertEqual((inv.tax_amount, inv.tax_amount_aed), (D("5.00"), D("18.36")))
		self.assertEqual(inv.lines[0].vat_aed, D("18.36"))
		self.assertEqual(inv.transaction_flags, "00000001")

	def test_both_choices_are_blocked(self):
		self.assert_blocked(self.foreign_invoice(uae_flag_export=1, uae_not_export=1), "not both")

	def test_foreign_customer_without_tax_number_is_blocked_unless_export(self):
		self.assert_blocked(self.foreign_invoice(w.ITEM_SERVICE), "enter their tax number")

	def test_credit_note_follows_the_original(self):
		original = self.foreign_invoice(w.ITEM_SERVICE, submit=True, uae_flag_export=1)
		inv = build(w.make_return(original))
		self.assert_valid(inv)
		self.assertEqual(inv.transaction_flags, "00000001")


class TestSellerWithoutTRN(MappingTestCase):
	"""Scenario 5: a company with a TIN only (MoF guidelines 18.1.1)."""

	TIN = "1009999999"

	def setUp(self):
		super().setUp()
		company = frappe.get_doc("Company", w.COMPANY)
		self.addCleanup(self.set_company, company.tax_id, company.uae_tin)
		self.set_company(None, self.TIN)

	def set_company(self, tax_id, tin):
		frappe.db.set_value("Company", w.COMPANY, {"tax_id": tax_id, "uae_tin": tin})
		frappe.clear_document_cache("Company", w.COMPANY)

	def test_tin_only_seller(self):
		si = w.make_invoice(w.CUSTOMER_ONBOARDED, [("_UAE Item O", 1, 300)], submit=False)
		settings = frappe.get_single("UAE E-Invoice Settings")
		settings.vat_accounts = []  # such a company has no VAT account
		inv = build(si, settings)
		self.assert_valid(inv, "seller_tin_only")
		self.assertEqual(inv.type_code, "480")
		self.assertIsNone(inv.seller.vat_id)
		self.assertEqual((inv.seller.tax_registration_id, inv.seller.endpoint_id), (self.TIN, self.TIN))

	def test_zero_rated_line_is_a_commercial_invoice(self):
		inv = build(w.make_invoice(w.CUSTOMER_ONBOARDED, [("_UAE Item Z", 1, 300)], submit=False))
		self.assert_valid(inv)
		self.assertEqual(inv.type_code, "480")
		self.assertIn("no TRN", inv.type_reason)

	def test_charging_vat_is_blocked(self):
		si = w.make_invoice(w.CUSTOMER_ONBOARDED, [(w.ITEM_SERVICE, 1, 100)], submit=False)
		self.assert_blocked(si, "Row 1 is standard rated", "has no TRN")

	def test_override_to_tax_invoice_is_blocked(self):
		si = w.make_invoice(
			w.CUSTOMER_ONBOARDED, [("_UAE Item O", 1, 100)], submit=False, uae_invoice_type_override="380"
		)
		self.assert_blocked(si, "cannot issue a tax invoice")

	def test_corporate_tax_number_is_refused_as_trn(self):
		company = frappe.get_doc("Company", w.COMPANY)
		company.tax_id = "100999999900001"
		with self.assertRaisesRegex(frappe.ValidationError, "Corporate Tax"):
			company.save()


class TestCreditNotes(MappingTestCase):
	def test_partial_credit_note(self):
		original = w.make_invoice(w.CUSTOMER_ONBOARDED, [(w.ITEM_GOODS, 3, 100), (w.ITEM_SERVICE, 1, 250)])
		inv = build(w.make_return(original, [(w.ITEM_GOODS, 1)]))
		self.assert_valid(inv, "credit_note_partial_381")
		self.assertEqual(inv.type_code, "381")
		self.assertEqual(inv.preceding_invoices[0].id, original.name)
		self.assertEqual((inv.lines[0].quantity, inv.totals.payable), (D(1), D("105.00")))

	def test_volume_discount_credit_note(self):
		original = w.make_invoice(w.CUSTOMER_ONBOARDED, [(w.ITEM_SERVICE, 10, 100)])
		inv = build(w.make_return(original, reason="VD"))
		self.assert_valid(inv, "credit_note_volume_discount")
		self.assertEqual(inv.credit_reason_code, "VD")
		self.assertEqual(inv.preceding_invoices, [])  # ibr-055-ae forbids it for VD

	def test_commercial_credit_note_is_81(self):
		original = w.make_invoice(w.CUSTOMER_ONBOARDED, [("_UAE Item E", 1, 300)])
		inv = build(w.make_return(original))
		self.assert_valid(inv, "credit_note_commercial_81")
		self.assertEqual(inv.type_code, "81")

	def test_credit_note_without_reason_is_blocked(self):
		original = w.make_invoice(w.CUSTOMER_ONBOARDED, [(w.ITEM_SERVICE, 1, 100)])
		self.assert_blocked(w.make_return(original, reason=None), "Credit Note Reason")


class TestCharges(MappingTestCase):
	"""Scenario 6: rows of the taxes table that are not VAT."""

	FREIGHT = f"Freight - {w.ABBR}"

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		w.ensure(
			"Account",
			cls.FREIGHT,
			{
				"account_name": "Freight",
				"company": w.COMPANY,
				"parent_account": frappe.db.get_value(
					"Account",
					{"company": w.COMPANY, "root_type": "Income", "is_group": 1},
					order_by="lft desc",
				),
			},
		)
		frappe.db.commit()  # nosemgrep: shared fixtures, like setup_world

	def invoice(self, lines, taxes, customer=w.CUSTOMER_ONBOARDED, **values):
		si = w.make_invoice(customer, lines, submit=False, taxes_and_charges=None, **values)
		si.taxes_and_charges = w.TAXES_TEMPLATE  # the default VAT category, without its rows
		si.set("taxes", taxes)
		si.save()
		si.submit()
		return si

	def freight(self, amount=100, **values):
		return {
			"charge_type": "Actual",
			"account_head": self.FREIGHT,
			"tax_amount": amount,
			"description": "Freight",
			**values,
		}

	def vat(self, charge_type="On Previous Row Total", row_id=1):
		return {
			"charge_type": charge_type,
			"row_id": row_id,
			"account_head": w.VAT_ACCOUNT,
			"rate": 5,
			"description": "VAT 5%",
		}

	def charges(self, inv):
		return [(ac.category.code, ac.amount) for ac in inv.allowances_charges if ac.is_charge]

	def test_freight_with_vat(self):
		inv = build(self.invoice([(w.ITEM_GOODS, 2, 500)], [self.freight(), self.vat()]))
		self.assert_valid(inv, "freight_with_vat")
		self.assertEqual(self.charges(inv), [("S", D("100.00"))])
		self.assertEqual(inv.lines[0].vat_aed, D("50.00"))  # the line without the freight's VAT
		t = inv.totals
		self.assertEqual(
			(t.line_extension, t.charge_total, t.tax_exclusive, inv.tax_amount, t.payable),
			(D("1000.00"), D("100.00"), D("1100.00"), D("55.00"), D("1155.00")),
		)

	def test_freight_vat_in_its_own_row(self):
		taxes = [self.vat("On Net Total", None), self.freight(), self.vat("On Previous Row Amount", 2)]
		inv = build(self.invoice([(w.ITEM_GOODS, 1, 1000)], taxes))
		self.assert_valid(inv)
		self.assertEqual((self.charges(inv), inv.tax_amount), ([("S", D("100.00"))], D("55.00")))

	def test_freight_follows_the_vat_of_the_items(self):
		si = self.invoice([(w.ITEM_GOODS, 1, 600), ("_UAE Item Z", 1, 400)], [self.freight(), self.vat()])
		inv = build(si)
		self.assert_valid(inv, "freight_mixed_vat")
		self.assertEqual(self.charges(inv), [("S", D("60.00")), ("Z", D("40.00"))])
		self.assertEqual(inv.tax_amount, D("33.00"))

	def test_freight_on_exempt_items(self):
		si = self.invoice([(w.ITEM_GOODS, 1, 600), ("_UAE Item E", 1, 400)], [self.freight(), self.vat()])
		self.assert_valid(build(si))

	def test_levy_without_vat(self):
		taxes = [self.vat("On Net Total", None), self.freight(10, uae_charge_vat_category="O")]
		inv = build(self.invoice([(w.ITEM_SERVICE, 1, 100)], taxes))
		self.assert_valid(inv, "levy_without_vat")
		self.assertEqual((self.charges(inv), inv.totals.payable), ([("O", D("10.00"))], D("115.00")))

	def test_percentage_charge(self):
		charge = self.freight(None, charge_type="On Net Total", rate=7)
		inv = build(self.invoice([(w.ITEM_SERVICE, 1, 100), (w.ITEM_GOODS, 3, 33.33)], [charge, self.vat()]))
		self.assert_valid(inv)
		self.assertEqual(self.charges(inv), [("S", D("14.00"))])

	def test_freight_with_discount_in_usd(self):
		si = self.invoice(
			[("_UAE Item Z", 3, 70), (w.ITEM_SERVICE, 1, 95)],
			[self.freight(33), self.vat()],
			customer=w.CUSTOMER_FOREIGN,
			currency="USD",
			conversion_rate=3.6725,
			additional_discount_percentage=7,
			apply_discount_on="Net Total",
		)
		self.assert_valid(build(si))

	def test_freight_on_a_credit_note(self):
		original = self.invoice([(w.ITEM_GOODS, 2, 500)], [self.freight(), self.vat()])
		inv = build(w.make_return(original))
		self.assert_valid(inv)
		self.assertEqual((self.charges(inv), inv.totals.payable), ([("S", D("100.00"))], D("1155.00")))

	def test_freight_on_reverse_charge_is_blocked(self):
		si = self.invoice([(w.ITEM_RCM, 1, 1000)], [self.freight(), self.vat()])
		self.assert_blocked(si, "reverse-charge items")

	def test_negative_charge_is_blocked(self):
		si = self.invoice([(w.ITEM_SERVICE, 1, 1000)], [self.freight(-5), self.vat()])
		self.assert_blocked(si, "Use a discount")


class TestGrandTotalDiscount(MappingTestCase):
	def discounted(self, lines, amount, **values):
		return w.make_invoice(
			w.CUSTOMER_ONBOARDED, lines, discount_amount=amount, apply_discount_on="Grand Total", **values
		)

	def test_discount_on_grand_total(self):
		"""105 less 5 including VAT: ERPNext lowers the net amounts, so the VAT falls too."""
		si = self.discounted([(w.ITEM_SERVICE, 1, 100)], 5)
		inv = build(si)
		self.assert_valid(inv, "grand_total_discount")
		self.assertEqual(inv.totals.tax_inclusive, D("100.00"))
		self.assertEqual(inv.totals.allowance_total, D("4.76"))
		self.assertEqual(inv.tax_amount, D("4.76"))

	def test_mixed_vat(self):
		lines = [(w.ITEM_SERVICE, 1, 333.33), (w.ITEM_GOODS, 7, 19.99), ("_UAE Item Z", 3, 45.5)]
		for amount in (1, 17.35, 100, 250.01):
			with self.subTest(amount=amount):
				inv = build(self.discounted(lines, amount))
				self.assert_valid(inv)


class TestTransactionTypes(MappingTestCase):
	"""Scenarios 11, 12 and 14 to 18 (BTAE-02)."""

	def invoice(self, customer=w.CUSTOMER_ONBOARDED, item=w.ITEM_SERVICE, submit=False, **values):
		return w.make_invoice(customer, [(item, 1, 100)], submit, **values)

	def test_free_zone(self):
		inv = build(self.invoice(uae_flag_free_zone=1))
		self.assert_valid(inv, "free_zone")
		self.assertEqual((inv.transaction_flags, inv.beneficiary_id), ("10000000", "100987654300003"))
		inv = build(self.invoice(uae_flag_free_zone=1, uae_beneficiary_id="100555555500003"))
		self.assert_valid(inv)
		self.assertEqual(inv.beneficiary_id, "100555555500003")

	def test_deemed_supply(self):
		inv = build(self.invoice(uae_flag_deemed_supply=1))
		self.assert_valid(inv, "deemed_supply")
		self.assertEqual((inv.transaction_flags, inv.buyer.endpoint_id), ("01000000", "9900000097"))
		self.assertEqual((inv.payment_means, inv.due_date), ([], None))

	def test_summary_invoice(self):
		si = self.invoice(uae_flag_summary_invoice=1)
		self.assert_blocked(si, "From Date / To Date")
		si.from_date, si.to_date = "2026-11-01", "2026-11-30"
		inv = build(si)
		self.assert_valid(inv, "summary_invoice")
		self.assertEqual(inv.transaction_flags, "00010000")

	def test_continuous_supply(self):
		si = self.invoice(uae_flag_continuous_supply=1, uae_billing_frequency="MTH")
		self.assert_blocked(si, "From Date / To Date")
		si.from_date, si.to_date = "2026-11-01", "2026-11-30"
		inv = build(si)
		self.assert_valid(inv, "continuous_supply")
		self.assertEqual((inv.transaction_flags, inv.billing_frequency), ("00001000", "MTH"))
		si.uae_billing_frequency = "OTH"
		self.assert_blocked(si, "explained in Remarks")

	def test_disclosed_agent_billing(self):
		si = self.invoice(uae_flag_agent_billing=1)
		self.assert_blocked(si, "Principal TRN")
		for wrong, message in (("123", "not a valid TRN"), (w.COMPANY_TRN, "your own TRN")):
			si.uae_principal_trn = wrong
			self.assert_blocked(si, message)
		si.uae_principal_trn = "100555555500003"
		inv = build(si)
		self.assert_valid(inv, "agent_billing")
		self.assertEqual(inv.transaction_flags, "00000100")

	def test_ecommerce(self):
		inv = build(self.invoice(uae_flag_ecommerce=1))
		self.assert_valid(inv, "ecommerce")
		self.assertEqual((inv.transaction_flags, inv.delivery.address.city), ("00000010", "Abu Dhabi"))

	def test_combined_types(self):
		inv = build(
			self.invoice(
				w.CUSTOMER_FOREIGN,
				"_UAE Item Z",
				currency="USD",
				conversion_rate=3.6725,
				uae_flag_free_zone=1,
				uae_flag_continuous_supply=1,
				uae_flag_ecommerce=1,
				uae_billing_frequency="QTR",
				from_date="2026-10-01",
				to_date="2026-12-31",
				uae_beneficiary_id="ABN51824753556",
			)
		)
		self.assert_valid(inv, "combined_types")
		self.assertEqual(inv.transaction_flags, "10001011")

	def test_commercial_invoice_types(self):
		for flag in ("uae_flag_free_zone", "uae_flag_continuous_supply", "uae_flag_ecommerce"):
			with self.subTest(flag=flag):
				inv = build(self.invoice(item="_UAE Item O", **{flag: 1}))
				self.assert_valid(inv)
				self.assertEqual(inv.type_code, "480")
		self.assert_blocked(self.invoice(item="_UAE Item O", uae_flag_deemed_supply=1), "needs a tax invoice")

	def test_credit_note_keeps_the_type(self):
		original = self.invoice(submit=True, uae_flag_free_zone=1)
		inv = build(w.make_return(original))
		self.assert_valid(inv)
		self.assertEqual((inv.type_code, inv.transaction_flags), ("381", "10000000"))


class TestBlocked(MappingTestCase):
	def test_cash_discount(self):
		si = w.make_invoice(w.CUSTOMER_ONBOARDED, [(w.ITEM_SERVICE, 1, 100)], submit=False)
		si.discount_amount, si.is_cash_or_non_trade_discount = 5, 1
		self.assert_blocked(si, "cash or non-trade discount")

	def test_uom_without_code(self):
		si = w.make_invoice(w.CUSTOMER_ONBOARDED, [(w.ITEM_SERVICE, 1, 100)])
		frappe.db.set_value("UOM", "Nos", "uae_unece_code", None)
		frappe.clear_cache(doctype="UOM")
		try:
			self.assert_blocked(si, "UOM", "Nos")
		finally:
			frappe.db.set_value("UOM", "Nos", "uae_unece_code", "H87")
			frappe.clear_cache(doctype="UOM")

	def test_charge_without_vat_or_category(self):
		si = w.make_invoice(w.CUSTOMER_ONBOARDED, [(w.ITEM_SERVICE, 1, 100)], submit=False)
		si.append(
			"taxes",
			{
				"charge_type": "Actual",
				"account_head": f"Excise 50% - {w.ABBR}",
				"tax_amount": 10,
				"description": "Freight",
			},
		)
		si.calculate_taxes_and_totals()
		self.assert_blocked(si, "Freight", "no VAT is charged", "On Previous Row Total")

	def test_margin_scheme(self):
		si = w.make_invoice(
			w.CUSTOMER_ONBOARDED, [(w.ITEM_SERVICE, 1, 100)], submit=False, uae_flag_margin_scheme=1
		)
		self.assert_blocked(si, "Margin Scheme is not supported")

	def test_debit_note(self):
		si = w.make_invoice(w.CUSTOMER_ONBOARDED, [(w.ITEM_SERVICE, 1, 100)], submit=False)
		si.is_debit_note = 1
		self.assert_blocked(si, "Debit notes")

	def test_allocated_advances(self):
		si = w.make_invoice(w.CUSTOMER_ONBOARDED, [(w.ITEM_SERVICE, 1, 100)], submit=False)
		si.append(
			"advances", {"reference_type": "Payment Entry", "reference_name": "PE-X", "allocated_amount": 50}
		)
		self.assert_blocked(si, "Deduct Advance")

	def test_consumer_customer_is_not_applicable(self):
		si = w.make_invoice(w.CUSTOMER_NOT_ONBOARDED, [(w.ITEM_SERVICE, 1, 100)], submit=False)
		frappe.db.set_value("Customer", w.CUSTOMER_NOT_ONBOARDED, "uae_einvoice_not_applicable", 1)
		frappe.clear_document_cache("Customer", w.CUSTOMER_NOT_ONBOARDED)
		try:
			with self.assertRaises(NotApplicable):
				build(si)
		finally:
			frappe.db.set_value("Customer", w.CUSTOMER_NOT_ONBOARDED, "uae_einvoice_not_applicable", 0)
			frappe.clear_document_cache("Customer", w.CUSTOMER_NOT_ONBOARDED)


class TestErpnextUaeTemplates(MappingTestCase):
	"""docs/upstream_issues.md 1: ERPNext's own UAE templates, invoice with explicit tax rows."""

	def test_zero_rated_line_charged_vat_is_blocked(self):
		frappe.db.set_value("Item Tax Template", f"UAE VAT Zero - {w.ABBR}", "uae_vat_category", "Z")
		w.ensure(
			"Item",
			"_UAE Zero ERPNext Template",
			{
				"item_code": "_UAE Zero ERPNext Template",
				"item_group": "All Item Groups",
				"stock_uom": "Nos",
				"is_stock_item": 0,
				"taxes": [{"item_tax_template": f"UAE VAT Zero - {w.ABBR}"}],
			},
		)
		si = frappe.get_doc(
			{
				"doctype": "Sales Invoice",
				"company": w.COMPANY,
				"customer": w.CUSTOMER_ONBOARDED,
				"due_date": frappe.utils.add_days(frappe.utils.nowdate(), 30),
				"items": [
					{"item_code": w.ITEM_SERVICE, "qty": 1, "rate": 100},
					{"item_code": "_UAE Zero ERPNext Template", "qty": 1, "rate": 100},
				],
				# As Data Import or the REST API would send them: the sales template's rows only.
				"taxes": [
					{
						"charge_type": "On Net Total",
						"account_head": w.VAT_ACCOUNT,
						"rate": 5,
						"description": "VAT 5%",
					}
				],
				"uae_einvoice_uuid": "00000000-0000-4000-8000-000000000001",
			}
		).insert()
		self.assertEqual(si.total_taxes_and_charges, 10)  # ERPNext charged both lines
		self.assert_blocked(
			si, "Row 2", "_UAE Zero ERPNext Template", "zero rated", "tax row 1", w.VAT_ACCOUNT
		)

	def test_standard_line_at_wrong_rate_is_blocked(self):
		"""An item without a tax template takes the row's rate; 10% is not a UAE VAT rate."""
		w.ensure(
			"Item",
			"_UAE No Template Item",
			{
				"item_code": "_UAE No Template Item",
				"item_group": "All Item Groups",
				"stock_uom": "Nos",
				"is_stock_item": 0,
			},
		)
		si = frappe.get_doc(
			{
				"doctype": "Sales Invoice",
				"company": w.COMPANY,
				"customer": w.CUSTOMER_ONBOARDED,
				"due_date": frappe.utils.add_days(frappe.utils.nowdate(), 30),
				"taxes_and_charges": w.TAXES_TEMPLATE,
				"items": [{"item_code": "_UAE No Template Item", "qty": 1, "rate": 100}],
				"taxes": [
					{
						"charge_type": "On Net Total",
						"account_head": w.VAT_ACCOUNT,
						"rate": 10,
						"description": "VAT",
					}
				],
				"uae_einvoice_uuid": "00000000-0000-4000-8000-000000000002",
			}
		).insert()
		self.assert_blocked(si, "_UAE No Template Item", "charged 10", "instead of 5%")


class TestVatRounding(MappingTestCase):
	"""Decision: subtotals are built from lines and reconciled with ERPNext's VAT total."""

	def vat_row(self, si):
		return next(t for t in si.taxes if t.account_head == w.VAT_ACCOUNT)

	def test_small_difference_is_absorbed(self):
		si = w.make_invoice(w.CUSTOMER_ONBOARDED, [(w.ITEM_SERVICE, 1, 100)], submit=False)
		self.vat_row(si).tax_amount_after_discount_amount += 0.01
		si.grand_total += 0.01
		inv = build(si)
		self.assertEqual(inv.tax_amount, D("5.01"))
		self.assertEqual(inv.subtotals[0].tax_amount, D("5.01"))

	def test_row_wise_tax_rounding_is_blocked(self):
		"""Accounts Settings > Round Tax Amount Row-wise: 10 x 0.015 VAT rounds to 0.20, not 0.15."""
		frappe.db.set_single_value("Accounts Settings", "round_row_wise_tax", 1)
		frappe.flags.round_row_wise_tax = 1
		try:
			si = w.make_invoice(w.CUSTOMER_ONBOARDED, [(w.ITEM_SERVICE, 1, 0.30)] * 10, submit=False)
			self.assertEqual(si.total_taxes_and_charges, 0.2)
			self.assert_blocked(si, "3.0 x 5% = 0.15")
		finally:
			frappe.db.set_single_value("Accounts Settings", "round_row_wise_tax", 0)
			frappe.flags.round_row_wise_tax = 0
		si = w.make_invoice(w.CUSTOMER_ONBOARDED, [(w.ITEM_SERVICE, 1, 0.30)] * 10, submit=False)
		self.assertEqual(build(si).tax_amount, D("0.15"))

	def test_large_difference_is_blocked(self):
		si = w.make_invoice(w.CUSTOMER_ONBOARDED, [(w.ITEM_SERVICE, 1, 100)], submit=False)
		self.vat_row(si).tax_amount_after_discount_amount += 0.05
		self.assert_blocked(si, "differs from ERPNext's VAT total")


class TestLaterScenarios(unittest.TestCase):
	"""Planned scenarios, kept visible in every test run until they are built."""

	@unittest.skip(LATER + ": #13 margin scheme (category N)")
	def test_margin_scheme(self): ...

	@unittest.skip(LATER + ": #19 item type S/B needs the SAC scheme version (spec_conflicts.md 8)")
	def test_service_accounting_code(self): ...

	@unittest.skip(LATER + ": #20 buyer identified by passport or Emirates ID")
	def test_passport_buyer(self): ...

	@unittest.skip("Not planned: #21 self-billing is out of scope")
	def test_self_billing(self): ...


class TestRoundingOfPrices(MappingTestCase):
	"""ibr-147-ae recalculates every line as quantity x price."""

	def test_prices_including_vat(self):
		si = w.make_invoice(w.CUSTOMER_ONBOARDED, [(w.ITEM_SERVICE, 3, 22.09)], submit=False)
		si.taxes[0].included_in_print_rate = 1
		si.save()
		si.submit()
		self.assert_valid(build(si))

	def test_half_a_cent(self):
		for price, amount in (("22.09", "11.04"), ("22.09", "11.05"), ("0.01", "0.00"), ("0.01", "0.01")):
			with self.subTest(price=price, amount=amount):
				exact = price_for_amount(D(price), D("0.5"), D(amount))
				self.assertLess(abs(exact * D("0.5") - D(amount)), D("0.005"))
				self.assertAlmostEqual(exact, D(price), places=3)

	def test_total_discount_with_reverse_charge(self):
		si = w.make_invoice(
			w.CUSTOMER_ONBOARDED,
			[(w.ITEM_RCM, 2, 500), (w.ITEM_SERVICE, 1, 100)],
			apply_discount_on="Grand Total",
			discount_amount=10,
		)
		inv = build(si)
		self.assert_valid(inv)
		self.assertGreater(inv.lines[0].allowance, 0)
		self.assertEqual({ac.category.code for ac in inv.allowances_charges}, {"S"})
