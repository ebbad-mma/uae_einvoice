"""What happens to an e-invoice when its Sales Invoice is cancelled or amended, when the
site moves from sandbox to production, and which documents are e-invoiced at all."""

import frappe

from uae_einvoice.einvoice import api, jobs
from uae_einvoice.tests import world as w
from uae_einvoice.tests.test_jobs import JobsTestCase


class TestCancel(JobsTestCase):
	def test_cancelled_while_queued_is_never_sent(self):
		si = self.submit()
		si.cancel()
		log = self.run_job(si)
		self.assertEqual((log.status, si.uae_einvoice_status), ("Cancelled", "Cancelled"))
		self.assertFalse(log.asp_reference)
		self.assertRaises(frappe.ValidationError, api.resend, si.name)

	def test_failed_can_be_cancelled(self):
		si = self.submit(lines=((w.ITEM_RCM_NO_GTIN, 1, 100),))
		self.assertEqual(self.run_job(si).status, "Failed")
		si.cancel()
		self.assertEqual(self.log_of(si).status, "Cancelled")

	def test_sent_in_production_cannot_be_cancelled(self):
		self.configure(environment="Production")
		self.addCleanup(self.configure, environment="Sandbox")
		si = self.submit()
		self.run_job(si)
		self.assertRaisesRegex(frappe.ValidationError, "credit note", si.cancel)
		jobs.poll_statuses()
		si.reload()
		self.assertEqual(si.uae_einvoice_status, "Accepted")
		self.assertRaisesRegex(frappe.ValidationError, "credit note", si.cancel)

	def test_sent_in_sandbox_can_be_cancelled(self):
		si = self.submit()
		self.run_job(si)
		si.cancel()
		self.assertEqual(self.log_of(si).status, "Cancelled")


class TestAmend(JobsTestCase):
	def test_copied_invoice_is_a_new_document(self):
		si = self.submit()
		self.run_job(si)
		copy = frappe.copy_doc(frappe.get_doc("Sales Invoice", si.name))
		copy.docstatus = 0  # Frappe does this itself, except in tests
		copy.insert()
		self.assertFalse(copy.uae_einvoice_log or copy.uae_einvoice_uuid or copy.uae_einvoice_status)

	def test_amended_invoice_is_a_new_document(self):
		si = self.submit()
		self.run_job(si)
		si.cancel()
		# The form's Amend button copies every field, no_copy ones included.
		new = frappe.copy_doc(si, ignore_no_copy=True)
		new.amended_from, new.docstatus = si.name, 0
		self.assertEqual(new.uae_einvoice_uuid, si.uae_einvoice_uuid)
		new.insert()
		for field in (
			"uae_einvoice_uuid",
			"uae_einvoice_log",
			"uae_einvoice_status",
			"uae_invoice_type_code",
		):
			self.assertFalse(new.get(field), field)
		new.submit()
		new.reload()
		self.assertNotEqual(new.uae_einvoice_uuid, si.uae_einvoice_uuid)
		self.assertNotEqual(new.uae_einvoice_log, si.uae_einvoice_log)


class TestEnvironmentSwitch(JobsTestCase):
	def go_live(self):
		self.configure(environment="Production")
		self.addCleanup(self.configure, environment="Sandbox")

	def test_queued_sandbox_invoice_is_not_sent_for_real(self):
		si = self.submit()
		self.go_live()
		log = self.run_job(si)
		self.assertEqual(log.status, "Failed")
		self.assertFalse(log.asp_reference)
		self.assertIn("Resend", log.error_message)

	def test_sandbox_invoice_can_be_issued_after_going_live(self):
		si = self.submit()
		self.run_job(si)
		jobs.poll_statuses()
		self.go_live()
		self.assertTrue(api.get_status(si.name)["can_resend"])
		api.resend(si.name)
		log = self.run_job(si)
		self.assertEqual((log.status, log.environment), ("Submitted", "Production"))
		jobs.poll_statuses()
		self.assertFalse(api.get_status(si.name)["can_resend"])
		self.assertRaises(frappe.ValidationError, api.resend, si.name)

	def test_sandbox_documents_are_not_polled_in_production(self):
		si = self.submit()
		self.run_job(si)
		self.go_live()
		jobs.poll_statuses()
		self.assertEqual(self.log_of(si).status, "Submitted")


class TestScope(JobsTestCase):
	def test_opening_invoice_is_not_an_e_invoice(self):
		si = w.make_invoice(w.CUSTOMER_ONBOARDED, [(w.ITEM_SERVICE, 1, 100)], submit=False)
		si.is_opening = "Yes"
		si.items[0].income_account = frappe.db.get_value(
			"Account", {"company": si.company, "account_name": "Temporary Opening"}
		)
		si.set("taxes", [])
		si.taxes_and_charges = None
		si.save()
		si.submit()
		si.reload()
		self.assertEqual(si.uae_einvoice_status, "Not Applicable")
		self.assertFalse(si.uae_einvoice_log)

	def test_row_without_item_code_has_a_clear_error(self):
		si = w.make_invoice(w.CUSTOMER_ONBOARDED, [(w.ITEM_SERVICE, 1, 100)], submit=False)
		si.uae_einvoice_uuid = None
		si.items[0].item_code = None
		si.items[0].income_account = frappe.db.get_value("Company", si.company, "default_income_account")
		si.save()
		si.submit()
		si.reload()
		log = self.run_job(si)
		self.assertNotIn("Unexpected", log.error_message or "")

	def test_cheap_item_whose_vat_rounds_to_zero(self):
		log = self.run_job(self.submit(lines=((w.ITEM_SERVICE, 1, 0.05), (w.ITEM_GOODS, 1, 100))))
		self.assertEqual(log.status, "Submitted", log.error_message)

	def test_text_is_plain_in_the_xml(self):
		si = w.make_invoice(w.CUSTOMER_ONBOARDED, [(w.ITEM_SERVICE, 1, 100)], submit=False)
		si.uae_einvoice_uuid = None
		si.items[0].description = "<p>Nuts &amp; bolts</p><p>M8</p>"
		si.remarks = "Thanks \x0b& see you"
		si.save()
		si.submit()
		si.reload()
		log = self.run_job(si)
		self.assertEqual(log.status, "Submitted", log.error_message)
		xml = api.get_xml(si.name)["xml"]
		self.assertNotIn("&amp;amp;", xml)
		self.assertNotIn("boltsM8", xml)
