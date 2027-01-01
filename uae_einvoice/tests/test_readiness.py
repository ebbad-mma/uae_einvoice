"""The readiness report: what must be fixed before invoices can be sent."""

import frappe

from uae_einvoice.compat import get_test_case_class
from uae_einvoice.einvoice import readiness
from uae_einvoice.tests import world as w
from uae_einvoice.uae_e_invoice.report.uae_e_invoice_readiness.uae_e_invoice_readiness import execute


class TestReadiness(get_test_case_class()):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		w.setup_world()

	def setUp(self):
		super().setUp()
		frappe.db.savepoint("readiness_test")

	def tearDown(self):
		frappe.db.rollback(save_point="readiness_test")
		frappe.clear_document_cache("Company", w.COMPANY)
		super().tearDown()

	def problems(self, record, invoices=0):
		return " ".join(
			f["problem"] for f in readiness.check(w.COMPANY, invoices=invoices) if f["record"] == record
		)

	def test_complete_setup_has_nothing_to_fix(self):
		si = w.make_invoice(w.CUSTOMER_ONBOARDED, [(w.ITEM_SERVICE, 1, 100)])
		findings = readiness.check(w.COMPANY, invoices=1)
		blocking = [f for f in findings if f["severity"] == readiness.BLOCKING]
		ours = {w.COMPANY, w.CUSTOMER_ONBOARDED, f"{w.CUSTOMER_ONBOARDED} Address-Billing", si.name}
		self.assertFalse([f for f in blocking if f["record"] in ours])
		self.assertIn("1 of the last 1", findings[-1]["problem"])

	def test_customer_problems(self):
		w.make_invoice(w.CUSTOMER_NOT_ONBOARDED, [(w.ITEM_SERVICE, 1, 100)])
		self.assertIn("no Peppol Endpoint", self.problems(w.CUSTOMER_NOT_ONBOARDED))
		frappe.db.set_value("Customer", w.CUSTOMER_NOT_ONBOARDED, "tax_id", None)
		self.assertIn("Has no tax number", self.problems(w.CUSTOMER_NOT_ONBOARDED))
		address = f"{w.CUSTOMER_NOT_ONBOARDED} Address-Billing"
		frappe.db.set_value("Address", address, "uae_emirate", None)
		self.assertIn("Emirate", self.problems(address))

	def test_reverse_charge_item_without_gtin(self):
		w.make_invoice(w.CUSTOMER_ONBOARDED, [(w.ITEM_RCM_NO_GTIN, 1, 100)])
		self.assertIn("GTIN", self.problems(w.ITEM_RCM_NO_GTIN))

	def test_trial_run_reports_each_problem_and_saves_nothing(self):
		si = w.make_invoice(w.CUSTOMER_ONBOARDED, [(w.ITEM_RCM_NO_GTIN, 1, 100)])
		frappe.db.set_value("Sales Invoice", si.name, "uae_einvoice_uuid", None)
		logs = frappe.db.count("UAE E-Invoice Log")
		self.assertIn("has no GTIN barcode", self.problems(si.name, invoices=1))
		self.assertEqual(frappe.db.count("UAE E-Invoice Log"), logs)
		self.assertIsNone(frappe.db.get_value("Sales Invoice", si.name, "uae_einvoice_uuid"))

	def test_old_invoices_do_not_block_for_ever(self):
		"""A submitted invoice cannot be corrected: once a newer one is right, it is only a hint."""
		old = [w.make_invoice(w.CUSTOMER_ONBOARDED, [(w.ITEM_RCM_NO_GTIN, 1, 100)]) for _ in range(2)]
		trial = [f for f in readiness.check(w.COMPANY, invoices=2) if f["record"] == old[1].name]
		self.assertEqual([f["severity"] for f in trial], ["Must Fix"])
		self.assertIn("in 1 more", trial[0]["problem"])  # one line, not one per invoice
		w.make_invoice(w.CUSTOMER_ONBOARDED, [(w.ITEM_SERVICE, 1, 100)])
		trial = [f for f in readiness.check(w.COMPANY, invoices=2) if f["record"] == old[1].name]
		self.assertEqual([f["severity"] for f in trial], ["Check"])

	def test_company_problems(self):
		frappe.db.set_value("Company", w.COMPANY, "uae_legal_reg_id", None)
		frappe.clear_document_cache("Company", w.COMPANY)
		self.assertIn("Legal Registration", self.problems(w.COMPANY))

	def test_report(self):
		columns, data, _message, _chart, summary = execute({"company": w.COMPANY, "invoices": 2})
		self.assertEqual({c["fieldname"] for c in columns}, set(data[0]))
		self.assertEqual(summary[0]["value"], sum(f["severity"] == "Must Fix" for f in data))
