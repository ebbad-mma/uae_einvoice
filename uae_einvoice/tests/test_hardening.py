"""Cases where the ASP's knowledge and ERPNext's can drift apart: answers that got lost, reports
that failed after delivery, settings changed halfway, and two jobs looking at one document."""

from unittest.mock import patch

import frappe

from uae_einvoice.asp.base import ASPStatus, ASPTimeout, StatusResult
from uae_einvoice.asp.mock import MockASPAdapter
from uae_einvoice.einvoice import api, jobs
from uae_einvoice.tests import world as w
from uae_einvoice.tests.test_jobs import JobsTestCase


class HardeningTestCase(JobsTestCase):
	def go_live(self):
		self.configure(environment="Production")
		self.addCleanup(self.configure, environment="Sandbox")

	def poll_with(self, *args, **kwargs):
		with patch.object(
			MockASPAdapter, "get_status", lambda _self, ref: StatusResult(ref, *args, **kwargs)
		):
			jobs.poll_statuses()


class TestCancelIssued(HardeningTestCase):
	def test_delivered_but_tax_report_failed(self):
		"""The buyer has it: only a credit note can reverse it, whatever happened to the report."""
		self.go_live()
		si = self.submit()
		self.run_job(si)
		self.poll_with(ASPStatus.REJECTED, ["report failed"], delivered=True)
		si.reload()
		self.assertEqual(si.uae_einvoice_status, "Rejected")
		self.assertRaisesRegex(frappe.ValidationError, "credit note", si.cancel)

	def test_rejected_before_delivery_can_be_cancelled(self):
		self.go_live()
		si = self.submit()
		self.run_job(si)
		self.poll_with(ASPStatus.REJECTED, ["wrong TRN"])
		si.reload()
		si.cancel()
		self.assertEqual(self.log_of(si).status, "Cancelled")

	def lost_answer(self):
		"""The ASP stored the document, but its answer never arrived."""
		send = MockASPAdapter.submit

		def submit(adapter, xml, **kwargs):
			send(adapter, xml, **kwargs)
			raise ASPTimeout("no answer")

		si = self.submit()
		with patch.object(MockASPAdapter, "submit", submit):
			log = self.run_job(si)
		self.assertEqual((log.status, log.retry_count), ("Queued", 1))
		return si

	def test_lost_answer(self):
		self.go_live()
		si = self.lost_answer()
		self.assertRaisesRegex(frappe.ValidationError, "already has", si.cancel)
		si.reload()
		self.assertEqual(self.run_job(si).status, "Submitted")

	def test_lost_answer_and_asp_unreachable(self):
		self.go_live()
		si = self.lost_answer()
		with patch.object(MockASPAdapter, "find_sent", side_effect=ASPTimeout("down")):
			self.assertRaisesRegex(frappe.ValidationError, "could not be checked", si.cancel)

	def test_never_arrived(self):
		self.go_live()
		self.configure(mock_scenario="Timeout")
		si = self.submit()
		self.run_job(si)
		si.cancel()
		self.assertEqual(self.log_of(si).status, "Cancelled")

	def test_never_tried_does_not_need_the_asp(self):
		self.go_live()
		si = self.submit()
		with patch.object(MockASPAdapter, "find_sent", side_effect=ASPTimeout("down")):
			si.cancel()
		self.assertEqual(self.log_of(si).status, "Cancelled")


class TestSettingsChangedHalfway(HardeningTestCase):
	def test_switched_off_while_queued(self):
		si = self.submit()
		self.configure(enabled=0)
		log = self.run_job(si)
		self.assertEqual((log.status, log.asp_reference), ("Queued", None))
		self.configure(enabled=1)
		self.assertEqual(self.run_job(si).status, "Submitted")

	def test_resend_while_switched_off(self):
		si = self.submit(lines=((w.ITEM_RCM_NO_GTIN, 1, 100),))
		self.assertEqual(self.run_job(si).status, "Failed")
		self.configure(enabled=0)
		self.assertFalse(api.get_status(si.name)["can_resend"])
		self.assertRaises(frappe.ValidationError, api.resend, si.name)

	def test_provider_changed_while_waiting(self):
		"""The log names the provider that got the document, or its status is never asked."""
		si = self.submit()
		frappe.db.set_value("UAE E-Invoice Log", si.uae_einvoice_log, "asp_adapter", "A-Cube")
		self.assertEqual(self.run_job(si).asp_adapter, "Mock")
		jobs.poll_statuses()
		self.assertEqual(self.log_of(si).status, "Accepted")


class TestPolling(HardeningTestCase):
	def test_changed_while_asking(self):
		"""An answer about an earlier submission must not overwrite what happened since."""
		si = self.submit()
		self.run_job(si)

		def get_status(_self, reference):
			frappe.db.set_value("UAE E-Invoice Log", si.uae_einvoice_log, "status", "Cancelled")
			return StatusResult(reference, ASPStatus.ACCEPTED)

		with patch.object(MockASPAdapter, "get_status", get_status):
			jobs.poll_statuses()
		self.assertEqual(self.log_of(si).status, "Cancelled")

	def test_waiting_documents_do_not_starve_the_others(self):
		"""Documents that never get a final answer (an unknown buyer) must not fill every batch."""
		invoices = [self.submit() for _ in range(3)]
		for si in invoices:
			self.run_job(si)
		asked = []

		def get_status(_self, reference):
			asked.append(reference)
			if len(asked) % 2:
				raise ASPTimeout("no answer")  # an error counts as asked, too
			return StatusResult(reference, ASPStatus.PENDING)

		references = {self.log_of(si).asp_reference for si in invoices}
		with patch.object(MockASPAdapter, "get_status", get_status), patch.object(jobs, "POLL_BATCH", 1):
			for _ in range(3 + frappe.db.count(jobs.LOG, {"status": "Submitted"}) - len(invoices)):
				jobs.poll_statuses()
		self.assertLessEqual(references, set(asked))

	def test_locks_are_released_after_each_document(self):
		"""200 slow lookups in one transaction would block payments on the first invoices."""
		for _i in range(3):
			self.run_job(self.submit())
		with patch.object(jobs, "_commit") as commit:
			jobs.poll_statuses()
		self.assertGreaterEqual(commit.call_count, 3)


class TestRoles(HardeningTestCase):
	def as_user(self, *roles):
		email = f"einvoice-{frappe.generate_hash(length=6)}@example.com"
		user = frappe.get_doc({"doctype": "User", "email": email, "first_name": "T", "send_welcome_email": 0})
		user.flags.no_welcome_mail = True
		user.insert(ignore_permissions=True)
		user.add_roles(*roles)
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user(email)

	def failed(self):
		si = self.submit(lines=((w.ITEM_RCM_NO_GTIN, 1, 100),))
		self.run_job(si)
		return si

	def test_accounts_user_sees_but_cannot_resend(self):
		si = self.failed()
		self.as_user("Accounts User")
		info = api.get_status(si.name)
		self.assertEqual((info["status"], info["can_resend"]), ("Failed", False))
		self.assertRaises(frappe.PermissionError, api.resend, si.name)
		self.assertRaises(frappe.PermissionError, api.reprocess_inbound, si.uae_einvoice_log)

	def test_accounts_manager_can_resend(self):
		si = self.failed()
		self.as_user("Accounts Manager")
		self.assertTrue(api.get_status(si.name)["can_resend"])
		api.resend(si.name)
		self.assertEqual(self.log_of(si).status, "Queued")

	def test_accounts_user_can_submit_and_cancel(self):
		"""The app's own records must not get in the way of a normal user's work."""
		self.as_user("Accounts User")
		si = self.submit()
		self.assertEqual(si.uae_einvoice_status, "Queued")
		si.cancel()
		self.assertEqual(si.uae_einvoice_status, "Cancelled")

	def test_other_users_see_nothing(self):
		si = self.failed()
		self.as_user("Employee")
		for call in (api.get_status, api.get_xml, api.resend):
			self.assertRaises(frappe.PermissionError, call, si.name)
		self.assertRaises(frappe.PermissionError, api.get_xml, log=si.uae_einvoice_log)

	def test_outcome_cannot_be_edited_by_hand(self):
		"""Through the API too: changing the status would lift the block on cancelling."""
		self.go_live()
		si = self.submit()
		self.run_job(si)
		self.as_user("Accounts Manager")
		log = self.log_of(si)
		log.status = "Failed"
		self.assertRaises(frappe.ValidationError, log.save)


class TestCreditNote(HardeningTestCase):
	def test_partial_return_after_issue(self):
		from erpnext.accounts.doctype.sales_invoice.sales_invoice import make_sales_return

		si = self.submit(lines=((w.ITEM_SERVICE, 4, 100),))
		self.run_job(si)
		note = make_sales_return(si.name)
		note.items[0].qty = -1
		note.uae_einvoice_uuid = None
		note.uae_credit_reason = note.uae_credit_reason or "DL8.61.1.A"
		note.insert()
		note.submit()
		note.reload()
		self.assertNotEqual(note.uae_einvoice_uuid, si.uae_einvoice_uuid)
		log = self.run_job(note)
		self.assertEqual((log.status, note.uae_invoice_type_code), ("Submitted", "381"), log.error_message)
		self.assertIn(si.name, api.get_xml(note.name)["xml"])
