"""Inbound: received PINT AE documents -> draft Purchase Invoices, never submitted."""

from datetime import date, timedelta
from decimal import Decimal as D
from unittest.mock import patch

import frappe

from uae_einvoice.asp.base import ASPTimeout
from uae_einvoice.asp.mock import queue_inbound, reset_mock_state
from uae_einvoice.compat import get_test_case_class
from uae_einvoice.einvoice import api, inbound
from uae_einvoice.einvoice.model import (
	Address,
	AllowanceCharge,
	EInvoice,
	Line,
	Party,
	PaymentMeans,
	PrecedingInvoice,
	TaxCategory,
	TaxSubtotal,
	Totals,
)
from uae_einvoice.einvoice.parser import ParseError, parse
from uae_einvoice.einvoice.serializer import to_xml
from uae_einvoice.einvoice.validation import validate
from uae_einvoice.tests import world as w
from uae_einvoice.tests.bootstrap import COMPANY_TRN

TestCase = get_test_case_class()
LOG = "UAE E-Invoice Log"
S5, Z0 = TaxCategory("S", D(5)), TaxCategory("Z", D(0))
_counter = iter(range(1, 10_000))


def line(item_id, name, qty, price, category=S5, gtin=None, unit="H87"):
	net = D(qty) * D(price)
	vat = (net * (category.percent or 0) / 100).quantize(D("0.01"))
	return Line(
		id="0",
		quantity=D(qty),
		unit_code=unit,
		net_amount=net,
		name=name,
		description=f"{name} from supplier",
		category=category,
		net_price=D(price),
		gross_price=D(price),
		price_discount=D(0),
		amount_aed=net + vat,
		vat_aed=vat,
		seller_item_id=item_id,
		gtin=gtin,
	)


def document(
	lines,
	type_code="380",
	number=None,
	seller_trn=w.SUPPLIER_TRN,
	buyer_tin=COMPANY_TRN[:10],
	buyer_trn=COMPANY_TRN,
	preceding=None,
):
	"""A PINT AE document from our test supplier to our test company."""
	for i, ln in enumerate(lines, 1):
		ln.id = str(i)
	subtotals = {}
	for ln in lines:
		key = (ln.category.code, ln.category.percent)
		st = subtotals.setdefault(key, TaxSubtotal(D(0), D(0), ln.category))
		st.taxable_amount += ln.net_amount
		st.tax_amount += ln.vat_aed or 0
	net = sum((ln.net_amount for ln in lines), D(0))
	tax = sum((st.tax_amount for st in subtotals.values()), D(0))
	is_cn = type_code in ("381", "81")
	return EInvoice(
		type_code=type_code,
		number=number or f"SUP-INV-{next(_counter):04d}-{frappe.generate_hash(length=4)}",
		uuid=frappe.generate_hash(length=8) + "-0000-4000-8000-000000000000",
		issue_date=date.today(),
		due_date=None if is_cn else date.today(),
		currency="AED",
		transaction_flags="00000000",
		seller=Party(
			name=w.SUPPLIER,
			endpoint_id=seller_trn[:10],
			address=Address("Industrial Area 1", "Sharjah", "SHJ", "AE"),
			vat_id=seller_trn,
			legal_id="CN-9999999",
			legal_id_type="TL",
			legal_authority="Sharjah Economic Development Department",
		),
		buyer=Party(
			name=w.COMPANY,
			endpoint_id=buyer_tin,
			address=Address("Sheikh Zayed Road", "Dubai", "DXB", "AE"),
			vat_id=buyer_trn,
			legal_id="CN-1234567",
			legal_id_type="TL",
			legal_authority="Dubai Economy and Tourism",
		),
		tax_amount=tax,
		subtotals=list(subtotals.values()),
		totals=Totals(line_extension=net, tax_exclusive=net, tax_inclusive=net + tax, payable=net + tax),
		lines=lines,
		payment_means=[] if is_cn else [PaymentMeans("30", account_id="AE070331234567890123456")],
		preceding_invoices=preceding or [],
		credit_reason_code="DL8.61.1.D" if is_cn else None,
	)


class TestInbound(TestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		w.setup_world()

	def setUp(self):
		reset_mock_state()
		settings = frappe.get_single("UAE E-Invoice Settings")
		settings.update(
			{"enabled": 1, "pull_inbound": 1, "mock_scenario": "Accept", "inbound_fallback_item": None}
		)
		settings.save()

	def tearDown(self):
		settings = frappe.get_single("UAE E-Invoice Settings")
		settings.update({"enabled": 0, "pull_inbound": 0, "inbound_fallback_item": None})
		settings.save()

	def receive(self, inv, reference=None, must_be_valid=True):
		xml = to_xml(inv)
		if must_be_valid:
			self.assertTrue(validate(xml).passed)  # the test documents themselves are valid PINT AE
		name = inbound.receive(reference or f"IN-{inv.number}", xml)
		inbound.process_inbound(name)
		log = frappe.get_doc(LOG, name)
		pi = frappe.get_doc("Purchase Invoice", log.reference_name) if log.reference_name else None
		return log, pi

	def test_fully_matched_creates_clean_draft(self):
		inv = document(
			[
				line(w.SUPPLIER_PART_NO, "Goods", 3, 100),  # by supplier part number
				line(None, "Phone", 1, 500, gtin=w.PURCHASE_GTIN),  # by GTIN
			]
		)
		log, pi = self.receive(inv)
		self.assertEqual(log.status, "Draft Created", log.review_notes)
		self.assertFalse(log.review_notes)
		self.assertEqual(pi.docstatus, 0)  # never submitted
		self.assertEqual((pi.supplier, pi.bill_no), (w.SUPPLIER, inv.number))
		self.assertEqual([r.item_code for r in pi.items], [w.ITEM_GOODS, w.ITEM_PURCHASED_GTIN])
		self.assertEqual(pi.grand_total, 840)
		self.assertEqual(pi.uae_einvoice_log, log.name)
		self.assertEqual(log.document_number, inv.number)

	def test_own_invoice_coming_back_needs_no_review(self):
		inv = document(
			[line(w.SUPPLIER_PART_NO, "Goods", 1, 100)], buyer_tin="1008888888", buyer_trn="100888888800003"
		)
		log, _pi = self.receive(inv)
		self.assertEqual(log.status, "Needs Review")  # not ours to book, and not sent by us
		frappe.get_doc(
			{"doctype": LOG, "direction": "Outbound", "status": "Accepted", "uuid": inv.uuid}
		).insert()
		log, pi = self.receive(inv, reference="IN-own-copy-" + inv.number)
		self.assertEqual((log.status, pi), ("Own Copy", None))

	def test_unknown_supplier_is_flagged_and_can_be_reprocessed(self):
		trn = "100888888800003"
		log, pi = self.receive(document([line(w.SUPPLIER_PART_NO, "Goods", 1, 100)], seller_trn=trn))
		self.assertIsNone(pi)
		self.assertEqual(log.status, "Needs Review")
		self.assertIn(trn, log.review_notes)
		self.assertFalse(frappe.db.exists("Supplier", {"tax_id": trn}))  # never created automatically

		supplier = frappe.get_doc(
			{
				"doctype": "Supplier",
				"supplier_name": "_UAE New Supplier",
				"supplier_type": "Company",
				"tax_id": trn,
			}
		).insert()
		self.assertEqual(api.reprocess_inbound(log.name), "Needs Review")  # item not mapped for this supplier
		log.reload()
		pi = frappe.get_doc("Purchase Invoice", log.reference_name) if log.reference_name else None
		self.assertIsNone(pi)
		self.assertIn("no matching item", log.review_notes)
		supplier.delete()

	def test_unknown_item_uses_fallback_and_is_flagged(self):
		frappe.db.set_single_value("UAE E-Invoice Settings", "inbound_fallback_item", w.ITEM_SERVICE)
		log, pi = self.receive(document([line("UNKNOWN-1", "Mystery part", 2, 50)]))
		self.assertEqual(log.status, "Needs Review")
		self.assertEqual(pi.docstatus, 0)
		self.assertEqual(pi.items[0].item_code, w.ITEM_SERVICE)
		self.assertEqual(pi.items[0].description, "Mystery part from supplier")
		self.assertIn("fallback item", pi.uae_einvoice_review)

	def test_unknown_item_without_fallback_creates_no_draft(self):
		log, pi = self.receive(document([line("UNKNOWN-1", "Mystery part", 2, 50)]))
		self.assertIsNone(pi)
		self.assertIn("no Fallback Item", log.review_notes)

	def test_unknown_unit_is_flagged(self):
		log, pi = self.receive(document([line(w.SUPPLIER_PART_NO, "Goods", 1, 100, unit="XZZ")]))
		self.assertIsNotNone(pi)
		self.assertIn("unit code XZZ", log.review_notes)

	def test_tax_category_without_template_is_flagged(self):
		# Margin scheme (N) has no Item Tax Template in the test company. A lone N line is
		# not valid PINT AE on its own, which does not matter here: inbound flags that too.
		inv = document([line(w.SUPPLIER_PART_NO, "Goods", 1, 100, category=TaxCategory("N", D(5)))])
		log, pi = self.receive(inv, must_be_valid=False)
		self.assertIsNotNone(pi)
		self.assertIn("VAT category N", log.review_notes)

	def test_zero_rated_line_uses_zero_template_when_item_allows_it(self):
		log, pi = self.receive(document([line(w.SUPPLIER_PART_NO_MIXED, "Mixed", 2, 100, category=Z0)]))
		self.assertEqual(log.status, "Draft Created", log.review_notes)
		self.assertEqual(pi.items[0].item_tax_template, w.TEMPLATE["Z"])
		self.assertEqual(pi.grand_total, 200)

	def test_zero_rated_line_on_standard_only_item_is_flagged(self):
		"""ERPNext swaps the template for the item's own; the draft then charges VAT."""
		log, pi = self.receive(document([line(w.SUPPLIER_PART_NO, "Goods", 2, 100, category=Z0)]))
		self.assertEqual(log.status, "Needs Review")
		self.assertEqual(pi.items[0].item_tax_template, w.TEMPLATE["S"])
		self.assertIn("only allows template", log.review_notes)
		self.assertIn("VAT differs", log.review_notes)

	def test_duplicate_bill_is_not_created_twice(self):
		inv = document([line(w.SUPPLIER_PART_NO, "Goods", 1, 100)])
		self.receive(inv, reference="IN-A")
		log, pi = self.receive(inv, reference="IN-B")  # same document, new ASP reference
		self.assertIsNone(pi)
		self.assertIn("already has supplier invoice number", log.review_notes)

	def test_same_reference_is_stored_once(self):
		inv = document([line(w.SUPPLIER_PART_NO, "Goods", 1, 100)])
		xml = to_xml(inv)
		self.assertEqual(inbound.receive("IN-SAME", xml), inbound.receive("IN-SAME", xml))

	def test_not_addressed_to_us(self):
		inv = document(
			[line(w.SUPPLIER_PART_NO, "Goods", 1, 100)], buyer_tin="1999999999", buyer_trn="199999999900003"
		)
		log, pi = self.receive(inv)
		self.assertIsNone(pi)
		self.assertIn("Not addressed to an enabled company", log.review_notes)

	def test_our_trn_with_foreign_endpoint_is_flagged(self):
		log, pi = self.receive(document([line(w.SUPPLIER_PART_NO, "Goods", 1, 100)], buyer_tin="1999999999"))
		self.assertEqual(pi.company, w.COMPANY)
		self.assertIn("Matched", log.review_notes)
		self.assertIn("is not its own", log.review_notes)

	def test_credit_note_becomes_draft_return(self):
		original_doc = document([line(w.SUPPLIER_PART_NO, "Goods", 3, 100)])
		_, original = self.receive(original_doc)
		original.submit()
		cn = document(
			[line(w.SUPPLIER_PART_NO, "Goods", 1, 100)],
			type_code="381",
			preceding=[PrecedingInvoice(original_doc.number, date.today())],
		)
		log, pi = self.receive(cn)
		self.assertEqual(log.status, "Draft Created", log.review_notes)
		self.assertEqual((pi.is_return, pi.return_against, pi.docstatus), (1, original.name, 0))
		self.assertEqual(pi.items[0].qty, -1)
		self.assertEqual(pi.grand_total, -105)

	def test_credit_note_with_a_discount_on_the_total(self):
		cn = document([line(w.SUPPLIER_PART_NO, "Goods", 1, 100)], type_code="381")
		cn.allowances_charges = [AllowanceCharge(False, D("10.00"), S5, reason="Discount", reason_code="95")]
		cn.subtotals = [TaxSubtotal(D("90.00"), D("4.50"), S5)]
		cn.tax_amount = D("4.50")
		cn.totals = Totals(
			line_extension=D("100.00"),
			tax_exclusive=D("90.00"),
			tax_inclusive=D("94.50"),
			payable=D("94.50"),
			allowance_total=D("10.00"),
		)
		cn.total_incl_vat_aed = D("94.50")
		_, pi = self.receive(cn, must_be_valid=False)
		self.assertEqual((pi.net_total, pi.grand_total), (-90, -94.5))

	def test_invoice_that_arrives_after_its_due_date(self):
		inv = document([line(w.SUPPLIER_PART_NO, "Goods", 1, 100)])
		inv.issue_date, inv.due_date = date.today() - timedelta(40), date.today() - timedelta(10)
		log, pi = self.receive(inv, must_be_valid=False)
		self.assertEqual(log.status, "Draft Created", log.review_notes)
		self.assertEqual(pi.due_date, inv.due_date)

	def test_due_date_on_the_document_wins_over_the_payment_terms(self):
		terms = frappe.get_doc(
			{
				"doctype": "Payment Terms Template",
				"template_name": frappe.generate_hash(length=8),
				"terms": [{"invoice_portion": 100, "credit_days": 30, "due_date_based_on": "Day(s) after invoice date"}],
			}
		).insert()
		frappe.db.set_value("Supplier", w.SUPPLIER, "payment_terms", terms.name)
		self.addCleanup(frappe.db.set_value, "Supplier", w.SUPPLIER, "payment_terms", None)
		for days in (10, 60):
			inv = document([line(w.SUPPLIER_PART_NO, "Goods", 1, 100)])
			inv.due_date = date.today() + timedelta(days)
			log, pi = self.receive(inv)
			self.assertEqual(log.status, "Draft Created", log.review_notes)
			self.assertEqual((pi.due_date, pi.payment_schedule[0].due_date), (inv.due_date, inv.due_date))

	def test_prices_with_more_decimals_than_erpnext_keeps(self):
		for type_code, sign in (("380", 1), ("381", -1)):
			inv = document(
				[line(w.SUPPLIER_PART_NO, "Screws", 1000, "0.4567"), line(w.SUPPLIER_PART_NO, "Nuts", 3, 20)],
				type_code=type_code,
			)
			for ln in inv.lines:
				ln.net_amount = ln.net_amount.quantize(D("0.01"))
			_, pi = self.receive(inv, must_be_valid=False)
			self.assertEqual((pi.net_total, pi.total_taxes_and_charges), (516.7 * sign, 25.84 * sign))
			self.assertEqual(pi.discount_amount, 3.3 * sign)
			self.assertNotIn("differs", pi.uae_einvoice_review or "")

	def test_wrong_total_is_still_reported(self):
		inv = document([line(w.SUPPLIER_PART_NO, "Goods", 2, 100)])
		inv.totals.tax_exclusive, inv.totals.tax_inclusive = D(150), D(160)
		log, pi = self.receive(inv, must_be_valid=False)
		self.assertEqual((log.status, pi.discount_amount), ("Needs Review", 0))
		self.assertIn("Total with VAT differs", log.review_notes)

	def test_long_item_name(self):
		inv = document([line(w.SUPPLIER_PART_NO, "Very long name " * 15, 1, 100)])
		log, pi = self.receive(inv)
		self.assertEqual(log.status, "Draft Created", log.review_notes)
		self.assertEqual(len(pi.items[0].item_name), 140)

	def test_two_units_with_the_same_code(self):
		"""The item's own unit settles which one is meant."""
		frappe.get_doc(
			{"doctype": "UOM", "uom_name": frappe.generate_hash(length=8), "uae_unece_code": "H87"}
		).insert()
		log, pi = self.receive(document([line(w.SUPPLIER_PART_NO, "Goods", 1, 100)]))
		self.assertEqual(log.status, "Draft Created", log.review_notes)
		self.assertEqual(pi.items[0].uom, "Nos")

	def test_two_tax_templates_with_the_same_category(self):
		"""The one the item allows is used, without a note."""
		own = frappe.get_doc("Item Tax Template", w.TEMPLATE["S"])
		other = frappe.copy_doc(own)
		other.title = "AAA " + frappe.generate_hash(length=6)
		other.insert()
		log, pi = self.receive(document([line(w.SUPPLIER_PART_NO, "Goods", 1, 100)]))
		self.assertEqual(log.status, "Draft Created", log.review_notes)
		self.assertEqual(pi.items[0].item_tax_template, own.name)

	def test_unreadable_document_fails(self):
		name = inbound.receive("IN-BROKEN", b"<not-ubl/>")
		inbound.process_inbound(name)
		self.assertEqual(frappe.db.get_value(LOG, name, "status"), "Failed")

	def test_pull_stores_then_acknowledges(self):
		inv = document([line(w.SUPPLIER_PART_NO, "Goods", 1, 100)])
		queue_inbound("IN-PULL-1", to_xml(inv))
		order = []
		real_receive = inbound.receive

		def tracking_receive(*args, **kwargs):
			order.append("stored")
			return real_receive(*args, **kwargs)

		with (
			patch.object(inbound, "receive", tracking_receive),
			patch(
				"uae_einvoice.asp.mock.MockASPAdapter.acknowledge",
				lambda self, ref: order.append("acknowledged"),
			),
			patch.object(inbound.frappe.db, "commit"),
		):
			inbound.pull_inbound()
		self.assertEqual(order, ["stored", "acknowledged"])
		log = frappe.get_doc(LOG, {"direction": "Inbound", "asp_reference": "IN-PULL-1"})
		self.assertEqual(log.status, "Draft Created", log.review_notes)

	def test_refused_draft_can_be_reprocessed(self):
		xml = to_xml(document([line(w.SUPPLIER_PART_NO, "Goods", 1, 100)]))
		queue_inbound("MOCK-IN-REFUSED", xml)
		refusal = frappe.ValidationError("Set an <b>expense account</b>")
		with (
			patch.object(inbound.frappe.db, "commit"),
			patch.object(inbound.frappe.db, "rollback"),
			patch.object(inbound, "process_inbound", side_effect=refusal),
		):
			inbound.pull_inbound()
		log = frappe.get_doc(LOG, {"asp_reference": "MOCK-IN-REFUSED"})
		self.assertEqual(log.status, "Needs Review")
		self.assertIn("Set an expense account", log.review_notes)
		self.assertEqual(api.reprocess_inbound(log.name), "Draft Created")

	def test_document_left_unprocessed_is_picked_up(self):
		"""The worker stopped between storing a document and processing it. The ASP does not send
		it again, so the next pull has to finish it."""
		xml = to_xml(document([line(w.SUPPLIER_PART_NO, "Goods", 1, 100)]))
		name = inbound.receive("MOCK-IN-LEFT", xml)
		self.assertEqual(frappe.db.get_value(LOG, name, "status"), "Received")
		with patch.object(inbound.frappe.db, "commit"):
			inbound.pull_inbound()
		self.assertEqual(frappe.db.get_value(LOG, name, "status"), "Draft Created")

	def test_left_document_is_picked_up_when_the_asp_is_down(self):
		name = inbound.receive("MOCK-IN-LEFT", to_xml(document([line(w.SUPPLIER_PART_NO, "Goods", 1, 100)])))
		with (
			patch.object(inbound.frappe.db, "commit"),
			patch("uae_einvoice.asp.mock.MockASPAdapter.fetch_inbound", side_effect=ASPTimeout("down")),
		):
			inbound.pull_inbound()
		self.assertEqual(frappe.db.get_value(LOG, name, "status"), "Draft Created")

	def test_deleted_draft_can_be_created_again(self):
		log, pi = self.receive(document([line(w.SUPPLIER_PART_NO, "Goods", 1, 100)]))
		self.assertRaisesRegex(frappe.ValidationError, "Delete it first", api.reprocess_inbound, log.name)
		frappe.delete_doc("Purchase Invoice", pi.name)
		log.reload()
		self.assertEqual((log.status, log.reference_name), ("Needs Review", None))
		self.assertIn(pi.name, log.review_notes)
		self.assertEqual(api.reprocess_inbound(log.name), "Draft Created")
		log.reload()
		self.assertTrue(frappe.db.exists("Purchase Invoice", log.reference_name))

	def test_unreadable_numbers_do_not_crash(self):
		xml = to_xml(document([line(w.SUPPLIER_PART_NO, "Goods", 1, 100)]))
		for old, new in (
			(b">1</cbc:InvoicedQuantity>", b">one</cbc:InvoicedQuantity>"),
			(b">100.00<", b">NaN<"),
		):
			self.assertIn(old, xml)
			parse(xml.replace(old, new))

	def test_overlong_number_and_markup_are_stored_safely(self):
		inv = document([line("NOPE", "<img src=x>Cable", 1, 100)], number="9" * 200)
		log, _pi = self.receive(inv, reference="IN-OVERLONG", must_be_valid=False)
		self.assertEqual(log.status, "Needs Review")
		self.assertEqual(len(log.document_number), 140)
		self.assertNotIn("<img", log.review_notes)

	def test_line_discount_is_in_the_rate(self):
		discounted = line(w.SUPPLIER_PART_NO, "Goods", 2, 100)
		discounted.allowance, discounted.allowance_reason = D(50), "Discount"
		discounted.net_amount, discounted.vat_aed, discounted.amount_aed = D(150), D("7.50"), D("157.50")
		log, pi = self.receive(document([discounted]))
		self.assertEqual((pi.items[0].rate, pi.grand_total), (75, 157.5))
		self.assertEqual(log.status, "Draft Created", log.review_notes)

	def test_doctype_is_refused(self):
		xml = to_xml(document([line(w.SUPPLIER_PART_NO, "Goods", 1, 100)]))
		start = xml.index(b"<Invoice")
		self.assertRaises(
			ParseError, parse, xml[:start] + b'<!DOCTYPE Invoice [<!ENTITY a "b">]>' + xml[start:]
		)

	def test_reprocess_needs_manager(self):
		log, _ = self.receive(document([line("UNKNOWN-1", "Mystery part", 1, 10)]))
		frappe.set_user("Guest")
		try:
			with self.assertRaises(frappe.PermissionError):
				api.reprocess_inbound(log.name)
		finally:
			frappe.set_user("Administrator")
