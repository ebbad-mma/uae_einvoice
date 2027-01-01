"""Customer advances: accounting in ERPNext and the e-invoice (MoF guidelines, Appendix 5)."""

from decimal import Decimal as D

import frappe

from uae_einvoice.einvoice import advances
from uae_einvoice.einvoice.mapping import build
from uae_einvoice.tests import world as w
from uae_einvoice.tests.test_mapping import MappingTestCase

Z_ITEM = "_UAE Item Z"


class AdvanceTestCase(MappingTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.db.set_single_value("Selling Settings", "allow_negative_rates_for_items", 0)
		cls.config = frappe._dict(advances.setup_advances(w.COMPANY))
		frappe.db.commit()  # nosemgrep: shared fixtures, like setup_world

	@classmethod
	def tearDownClass(cls):
		frappe.db.set_single_value("Selling Settings", "allow_negative_rates_for_items", 0)
		frappe.db.set_single_value(advances.SETTINGS, "restrict_negative_rates", 0)
		frappe.db.commit()  # nosemgrep: restores shared settings
		super().tearDownClass()

	def advance(self, net, category="S", submit=True, customer=w.CUSTOMER_ONBOARDED, **values):
		si = w.make_invoice(customer, [(self.config.item, 1, net)], submit=False, **values)
		si.items[0].item_tax_template = w.TEMPLATE[category]
		si.save()
		if submit:
			si.submit()
		return si

	def final(self, lines, *deductions, submit=False, customer=w.CUSTOMER_ONBOARDED, **values):
		"""deductions: (advance invoice, net amount)."""
		si = w.make_invoice(customer, lines, submit=False, **values)
		self.deduct(si, *deductions)
		if submit:
			si.submit()
		return si

	def deduct(self, si, *deductions):
		open_rows = advances.get_open_advances(si.company, si.customer, si.currency, exclude=si.name)
		for name, net in deductions:
			row = next((r for r in open_rows if r["advance_invoice"] == name), {})
			si.append(
				"items",
				{
					"item_code": self.config.item,
					"qty": 1,
					"rate": -net,
					"price_list_rate": 0,
					"income_account": row.get("income_account"),
					"item_tax_template": row.get("item_tax_template"),
					"uae_advance_invoice": name,
				},
			)
		si.save()

	def left(self, advance, category="S"):
		return advances.balances(advance.name).get(w.TEMPLATE[category], 0)

	def ledger(self, si):
		rows = frappe.get_all(
			"GL Entry", {"voucher_no": si.name, "is_cancelled": 0}, ["account", "debit", "credit"]
		)
		return {r.account: r.credit - r.debit for r in rows}


class TestAdvanceInvoicing(AdvanceTestCase):
	def test_guideline_example(self):
		"""Appendix 5: 10,000 + VAT with 1,000 + VAT in advance."""
		adv = self.advance(1000)
		inv = build(adv)
		self.assert_valid(inv, "advance_invoice")
		self.assertEqual((inv.type_code, inv.totals.payable), ("380", D("1050.00")))
		self.assertEqual(self.ledger(adv)[self.config.account], 1000)  # a liability, not income

		si = self.final([(w.ITEM_SERVICE, 1, 10000)], (adv.name, 1000), submit=True)
		inv = build(si)
		self.assert_valid(inv, "advance_final_invoice")
		self.assertEqual(
			(inv.totals.line_extension, inv.tax_amount, inv.totals.payable),
			(D("9000.00"), D("450.00"), D("9450.00")),
		)
		self.assertIsNone(inv.totals.prepaid)
		self.assertEqual([p.id for p in inv.preceding_invoices], [adv.name])
		self.assertEqual(len(inv.lines), 1)  # no negative line
		ledger = self.ledger(si)
		self.assertEqual(ledger[self.config.account], -1000)
		self.assertEqual(ledger[si.items[0].income_account], 10000)
		self.assertEqual(self.left(adv), 0)

	def inclusive_final(self, lines, *deductions):
		"""deductions: (advance invoice, VAT category, amount with VAT), as the button enters them."""
		si = w.make_invoice(w.CUSTOMER_ONBOARDED, lines, submit=False)
		si.taxes[0].included_in_print_rate = 1
		for name, category, gross in deductions:
			si.append(
				"items",
				{
					"item_code": self.config.item,
					"qty": 1,
					"rate": -gross,
					"price_list_rate": 0,
					"income_account": self.config.account,
					"item_tax_template": w.TEMPLATE[category],
					"uae_advance_invoice": name,
				},
			)
		si.save()
		si.submit()
		return si

	def test_deduct_from_prices_including_vat(self):
		adv = self.advance(1000)
		si = self.inclusive_final([(w.ITEM_SERVICE, 1, 10500)], (adv.name, "S", 1050))
		inv = build(si)
		self.assert_valid(inv)
		self.assertEqual(
			(inv.totals.line_extension, inv.tax_amount, inv.totals.payable),
			(D("9000.00"), D("450.00"), D("9450.00")),
		)
		self.assertEqual(self.ledger(si)[self.config.account], -1000)
		self.assertEqual(self.left(adv), 0)

	def test_deduct_from_prices_including_vat_with_odd_cents(self):
		for net in (33.33, 0.11, 777.77):
			adv = self.advance(net)
			si = self.inclusive_final(
				[(w.ITEM_SERVICE, 3, 433.37), (w.ITEM_GOODS, 7, 11.11)],
				(adv.name, "S", float(round(D(str(net)) * D("1.05"), 2))),
			)
			self.assertLessEqual(abs(self.left(adv)), 0.01, net)  # newer ERPNext carries a cent
			inv = build(si)
			self.assert_valid(inv)
			# ERPNext's total follows the prices with VAT, so net plus VAT can be a cent off.
			self.assertLessEqual(abs(inv.totals.tax_inclusive - D(str(si.grand_total))), D("0.01"))

	def test_one_cent_of_rounding_is_allowed_but_no_more(self):
		adv = self.advance(33.33)
		with self.assertRaisesRegex(frappe.ValidationError, "left to deduct"):
			self.inclusive_final([(w.ITEM_SERVICE, 1, 1050)], (adv.name, "S", 35.05))
		self.inclusive_final([(w.ITEM_SERVICE, 1, 1050)], (adv.name, "S", 35.01))  # 33.34
		still_open = advances.get_open_advances(w.COMPANY, w.CUSTOMER_ONBOARDED, "AED")
		self.assertNotIn(adv.name, [row["advance_invoice"] for row in still_open])

	def test_deduct_from_prices_including_vat_with_two_treatments(self):
		standard, zero = self.advance(200), self.advance(300, category="Z")
		si = self.inclusive_final(
			[(w.ITEM_SERVICE, 1, 1050), (Z_ITEM, 1, 1000)], (standard.name, "S", 210), (zero.name, "Z", 300)
		)
		inv = build(si)
		self.assert_valid(inv)
		self.assertEqual([line.net_amount for line in inv.lines], [D("800.00"), D("700.00")])
		self.assertEqual((inv.tax_amount, inv.totals.payable), (D("40.00"), D("1540.00")))
		self.assertEqual((self.left(standard), self.left(zero, "Z")), (0, 0))

	def test_advance_is_shared_between_lines(self):
		adv = self.advance(3000)
		inv = build(self.final([(w.ITEM_SERVICE, 1, 6000), (w.ITEM_GOODS, 1, 4000)], (adv.name, 3000)))
		self.assert_valid(inv)
		self.assertEqual([line.net_amount for line in inv.lines], [D("4200.00"), D("2800.00")])
		self.assertEqual([line.vat_aed for line in inv.lines], [D("210.00"), D("140.00")])

	def test_uneven_shares_add_up(self):
		adv = self.advance(100)
		inv = build(
			self.final([(w.ITEM_SERVICE, 1, 33.33)] * 3 + [(w.ITEM_GOODS, 7, 11.11)], (adv.name, 100))
		)
		self.assert_valid(inv)
		self.assertEqual(sum(line.allowance for line in inv.lines), D("100.00"))

	def test_only_lines_with_the_same_vat_are_reduced(self):
		"""Appendix 5, example 2."""
		adv = self.advance(3000)
		inv = build(self.final([(w.ITEM_SERVICE, 1, 6000), (Z_ITEM, 1, 4000)], (adv.name, 3000)))
		self.assert_valid(inv)
		self.assertEqual([line.net_amount for line in inv.lines], [D("3000.00"), D("4000.00")])

	def test_advance_larger_than_matching_lines_is_blocked(self):
		adv = self.advance(3000)
		si = self.final([(w.ITEM_SERVICE, 1, 1000), (Z_ITEM, 1, 4000)], (adv.name, 3000))
		self.assert_blocked(si, "3,000.00 is more than the 1,000.00", "same VAT category (S)")

	def test_advances_with_two_vat_treatments(self):
		standard, zero = self.advance(500), self.advance(200, "Z")
		si = self.final(
			[(w.ITEM_SERVICE, 1, 1000), (Z_ITEM, 1, 1000)], (standard.name, 500), (zero.name, 200)
		)
		inv = build(si)
		self.assert_valid(inv)
		self.assertEqual([line.net_amount for line in inv.lines], [D("500.00"), D("800.00")])
		self.assertEqual(inv.tax_amount, D("25.00"))
		self.assertEqual([p.id for p in inv.preceding_invoices], [standard.name, zero.name])

	def test_part_used_and_several_advances(self):
		first, second = self.advance(1000), self.advance(500)
		self.final([(w.ITEM_SERVICE, 1, 2000)], (first.name, 400), submit=True)
		self.assertEqual(self.left(first), 600)
		si = self.final([(w.ITEM_SERVICE, 1, 5000)], (first.name, 600), (second.name, 500), submit=True)
		self.assert_valid(build(si))
		names = [
			r["advance_invoice"] for r in advances.get_open_advances(w.COMPANY, w.CUSTOMER_ONBOARDED, "AED")
		]
		self.assertNotIn(first.name, names)
		self.assertNotIn(second.name, names)

	def test_full_advance(self):
		adv = self.advance(1000)
		inv = build(self.final([(w.ITEM_SERVICE, 1, 1000)], (adv.name, 1000)))
		self.assert_valid(inv)
		self.assertEqual(inv.totals.payable, D("0.00"))

	def test_with_freight(self):
		"""VAT on the freight is charged in full; only the goods were paid in advance."""
		adv = self.advance(300)
		si = self.final([(w.ITEM_SERVICE, 1, 1000)], (adv.name, 300))
		income = frappe.db.get_value("Account", {"company": w.COMPANY, "root_type": "Income", "is_group": 0})
		freight = {
			"charge_type": "Actual",
			"account_head": income,
			"tax_amount": 70,
			"description": "Freight",
		}
		vat = {
			"charge_type": "On Previous Row Total",
			"row_id": 1,
			"account_head": w.VAT_ACCOUNT,
			"rate": 5,
			"description": "VAT",
		}
		si.set("taxes", [freight, vat])
		si.save()
		inv = build(si)
		self.assert_valid(inv)
		self.assertEqual(
			(inv.lines[0].net_amount, inv.totals.charge_total, inv.tax_amount),
			(D("700.00"), D("70.00"), D("38.50")),
		)

	def test_foreign_currency(self):
		usd = {"customer": w.CUSTOMER_FOREIGN, "currency": "USD", "conversion_rate": 3.6725}
		adv = self.advance(300, "Z", **usd)
		inv = build(self.final([(Z_ITEM, 1, 1000)], (adv.name, 300), **usd))
		self.assert_valid(inv)
		self.assertEqual((inv.totals.payable, inv.lines[0].amount_aed), (D("700.00"), D("2570.75")))
		self.assertEqual(inv.transaction_flags, "00000001")


class TestAdvanceControls(AdvanceTestCase):
	def test_cannot_deduct_twice(self):
		adv = self.advance(1000)
		self.final([(w.ITEM_SERVICE, 1, 2000)], (adv.name, 800), submit=True)
		with self.assertRaisesRegex(frappe.ValidationError, "200.00"):
			self.final([(w.ITEM_SERVICE, 1, 2000)], (adv.name, 300))

	def test_two_drafts_cannot_both_be_submitted(self):
		adv = self.advance(1000)
		drafts = [self.final([(w.ITEM_SERVICE, 1, 2000)], (adv.name, 1000)) for _ in range(2)]
		drafts[0].submit()
		self.assertRaises(frappe.ValidationError, drafts[1].submit)

	def test_other_customer_or_draft_advance_is_refused(self):
		other = self.advance(100, customer=w.CUSTOMER_NOT_ONBOARDED)
		draft = self.advance(100, submit=False)
		for name, message in ((other.name, "different customer"), (draft.name, "not a submitted")):
			with self.assertRaisesRegex(frappe.ValidationError, message):
				self.final([(w.ITEM_SERVICE, 1, 500)], (name, 100))

	def test_negative_rate_is_still_refused_elsewhere(self):
		with self.assertRaisesRegex(frappe.ValidationError, "negative"):
			w.make_invoice(w.CUSTOMER_ONBOARDED, [(w.ITEM_SERVICE, 1, 100), (w.ITEM_GOODS, 1, -10)], False)

	def test_additional_discount_is_refused(self):
		adv = self.advance(100)
		with self.assertRaisesRegex(frappe.ValidationError, "Additional discounts"):
			self.final(
				[(w.ITEM_SERVICE, 1, 500)], (adv.name, 100), discount_amount=10, apply_discount_on="Net Total"
			)

	def test_used_advance_cannot_be_cancelled_or_credited(self):
		adv = self.advance(1000)
		self.final([(w.ITEM_SERVICE, 1, 2000)], (adv.name, 600), submit=True)
		with self.assertRaisesRegex(frappe.ValidationError, "more than advance invoice"):
			w.make_return(adv)
		adv.reload()
		self.assertRaises(frappe.LinkExistsError, adv.cancel)

	def test_credit_notes_release_the_balance(self):
		adv = self.advance(1000)
		si = self.final([(w.ITEM_SERVICE, 1, 2000)], (adv.name, 1000), submit=True)
		credit = w.make_return(si)
		self.assertEqual(self.left(adv), 1000)
		inv = build(credit)
		self.assert_valid(inv, "advance_final_credit_note")
		self.assertEqual((inv.type_code, inv.totals.payable), ("381", D("1050.00")))
		self.assertEqual([p.id for p in inv.preceding_invoices], [si.name])

		self.final([(w.ITEM_SERVICE, 1, 3000)], (adv.name, 1000), submit=True)
		credit.reload()
		with self.assertRaisesRegex(frappe.ValidationError, "more than advance invoice"):
			credit.cancel()

	def test_unused_advance_can_be_refunded(self):
		adv = self.advance(1000)
		inv = build(w.make_return(adv))
		self.assert_valid(inv)
		self.assertEqual(self.left(adv), 0)

	def test_setup_is_repeatable_and_needs_a_manager(self):
		self.assertEqual(advances.setup_advances(w.COMPANY), dict(self.config))
		frappe.set_user("Guest")
		self.addCleanup(frappe.set_user, "Administrator")
		self.assertRaises(frappe.PermissionError, advances.setup_advances, w.COMPANY)


class TestAdvanceFromSalesOrder(AdvanceTestCase):
	def order(self, inclusive=False):
		so = frappe.get_doc(
			{
				"doctype": "Sales Order",
				"company": w.COMPANY,
				"customer": w.CUSTOMER_ONBOARDED,
				"delivery_date": frappe.utils.add_days(None, 30),
				"currency": "AED",
				"conversion_rate": 1,
				"taxes_and_charges": w.TAXES_TEMPLATE,
				"items": [
					{"item_code": w.ITEM_SERVICE, "qty": 1, "rate": 6000, "price_list_rate": 6000},
					{"item_code": Z_ITEM, "qty": 1, "rate": 4000, "price_list_rate": 4000},
				],
			}
		)
		so.set_taxes()
		so.insert()
		if inclusive:
			so.taxes[0].included_in_print_rate = 1
			so.save()
		so.submit()
		return so

	def test_advance_and_final_invoice(self):
		from erpnext.selling.doctype.sales_order.sales_order import make_sales_invoice

		so = self.order()
		adv = frappe.get_doc(advances.make_advance_invoice(so.name, 30))
		adv.uae_einvoice_uuid = frappe.generate_hash()
		adv.insert()
		adv.submit()
		self.assert_valid(build(adv))
		self.assertEqual([row.net_amount for row in adv.items], [1800, 1200])
		self.assertEqual(adv.total_taxes_and_charges, 90)

		si = make_sales_invoice(so.name)
		si.uae_einvoice_uuid = frappe.generate_hash()
		si.insert()
		open_rows = advances.get_open_advances(
			w.COMPANY, si.customer, "AED", sales_orders=frappe.as_json([so.name])
		)
		self.assertEqual([r["same_order"] for r in open_rows[:2]], [1, 1])
		for row in open_rows[:2]:
			si.append(
				"items",
				{
					"item_code": row["item_code"],
					"qty": 1,
					"rate": -row["available"],
					"price_list_rate": 0,
					"item_tax_template": row["item_tax_template"],
					"income_account": row["income_account"],
					"uae_advance_invoice": row["advance_invoice"],
				},
			)
		si.save()
		si.submit()
		inv = build(si)
		self.assert_valid(inv)
		self.assertEqual([line.net_amount for line in inv.lines], [D("4200.00"), D("2800.00")])
		self.assertEqual(inv.tax_amount, D("210.00"))
		so.reload()
		self.assertEqual(so.per_billed, 100)

	def test_order_with_prices_including_vat(self):
		"""The advance is a percentage of the net order total; VAT comes on top of it."""
		template_row = {"parent": w.TAXES_TEMPLATE}
		frappe.db.set_value("Sales Taxes and Charges", template_row, "included_in_print_rate", 1)
		self.addCleanup(
			frappe.db.set_value, "Sales Taxes and Charges", template_row, "included_in_print_rate", 0
		)
		so = self.order(inclusive=True)
		adv = frappe.get_doc(advances.make_advance_invoice(so.name, 30))
		adv.uae_einvoice_uuid = frappe.generate_hash()
		adv.insert()
		self.assertAlmostEqual(adv.net_total, so.net_total * 0.3, 1)
		self.assertAlmostEqual(adv.grand_total, so.grand_total * 0.3, 1)
		self.assert_valid(build(adv))

	def test_more_than_the_order_is_refused(self):
		so = self.order()
		adv = frappe.get_doc(advances.make_advance_invoice(so.name, 80))
		adv.insert()
		adv.submit()
		with self.assertRaisesRegex(frappe.ValidationError, "already invoiced"):
			advances.make_advance_invoice(so.name, 30)
