"""Readable e-invoice print, rendered from the stored XML."""

from datetime import date
from decimal import Decimal as D

import frappe

from uae_einvoice.einvoice import inbound
from uae_einvoice.einvoice.model import PrecedingInvoice
from uae_einvoice.einvoice.render import render_einvoice
from uae_einvoice.einvoice.serializer import to_xml
from uae_einvoice.tests import world as w
from uae_einvoice.tests.test_api import ensure_user
from uae_einvoice.tests.test_inbound import Z0, document, line
from uae_einvoice.tests.test_jobs import JobsTestCase


class TestRender(JobsTestCase):
	def stored(self, inv) -> str:
		return inbound.receive(f"IN-{inv.number}", to_xml(inv))

	def test_sent_invoice_through_print_pipeline(self):
		si = self.submit(lines=((w.ITEM_GOODS, 2, 100),))
		self.run_job(si)
		html = frappe.get_print("UAE E-Invoice Log", si.uae_einvoice_log, "UAE E-Invoice")
		for text in (
			"Tax Invoice",
			"Sent",
			si.name,
			"100123456700003",
			"0235:1009876543",
			"Standard rate",
			"210.00",
		):
			self.assertIn(text, html)
		self.assertIn("Passed UBL 2.1 schema and PINT AE validation", html)

	def test_received_invoice_shows_supplier_lines(self):
		html = render_einvoice(
			self.stored(
				document(
					[line("XYZ-1", "Industrial gasket", 4, 25), line("Z-1", "Export", 1, 80, category=Z0)]
				)
			)
		)
		for text in ("Received", "Industrial gasket", "Seller ref XYZ-1", "Zero rated", w.SUPPLIER):
			self.assertIn(text, html)

	def test_supplier_markup_is_escaped(self):
		html = render_einvoice(self.stored(document([line("X", '<script>alert("x")</script>', 1, 10)])))
		self.assertNotIn("<script>", html)
		self.assertIn("&lt;script&gt;", html)

	def test_titles(self):
		for code, title in (("380", "Tax Invoice"), ("381", "Tax Credit Note")):
			inv = document(
				[line("X", "Thing", 1, 10)],
				type_code=code,
				preceding=[PrecedingInvoice("SUP-ORIG-1", date.today())] if code == "381" else None,
			)
			html = render_einvoice(self.stored(inv))
			self.assertIn(title, html)
		self.assertIn("DL8.61.1.D", html)  # credit note reason
		self.assertIn("SUP-ORIG-1", html)  # preceding invoice

	def test_foreign_currency_shows_aed_totals(self):
		inv = document([line("X", "Thing", 100, 10)])
		inv.currency, inv.tax_currency, inv.exchange_rate = "USD", "AED", D("3.6725")
		inv.tax_amount_aed, inv.total_incl_vat_aed = D("183.63"), D("3856.13")
		for ln in inv.lines:
			ln.amount_aed = D("3856.13")
		html = render_einvoice(self.stored(inv))
		for text in ("1 USD = 3.6725 AED", "Total VAT in AED", "183.63", "3,856.13"):
			self.assertIn(text, html)

	def test_needs_read_permission(self):
		name = self.stored(document([line("X", "Thing", 1, 10)]))
		if not frappe.db.exists("Role", "_UAE No Access"):
			frappe.get_doc({"doctype": "Role", "role_name": "_UAE No Access", "desk_access": 1}).insert()
		frappe.set_user(ensure_user("uae-no-access@example.com", ["_UAE No Access"]))
		try:
			with self.assertRaises(frappe.PermissionError):
				render_einvoice(name)
		finally:
			frappe.set_user("Administrator")
