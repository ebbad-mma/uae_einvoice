"""Form API: status, Resend, Send and View XML, including permission checks."""

import frappe

from uae_einvoice.einvoice import api, jobs
from uae_einvoice.tests import world as w
from uae_einvoice.tests.test_jobs import JobsTestCase

ACCOUNTS_USER = "uae-accounts-user@example.com"


def ensure_user(email: str, roles: list[str]):
	if not frappe.db.exists("User", email):
		frappe.get_doc(
			{"doctype": "User", "email": email, "first_name": email.split("@")[0], "send_welcome_email": 0}
		).insert(ignore_permissions=True)
	user = frappe.get_doc("User", email)
	user.set("roles", [])
	user.add_roles(*roles)
	return email


class TestApi(JobsTestCase):
	def tearDown(self):
		frappe.set_user("Administrator")

	def failed_invoice(self):
		self.configure(mock_scenario="Auth Error")
		si = self.submit()
		self.run_job(si)
		self.configure(mock_scenario="Accept")
		return si

	def test_status_for_failed_invoice(self):
		info = api.get_status(self.failed_invoice().name)
		self.assertEqual(info["status"], "Failed")
		self.assertIn("ASPAuthError", info["error_message"])
		self.assertTrue(info["can_resend"])

	def test_resend_failed_keeps_uuid_and_resets_retries(self):
		si = self.failed_invoice()
		frappe.db.set_value("UAE E-Invoice Log", si.uae_einvoice_log, "retry_count", 4)
		self.enqueue.reset_mock()
		api.resend(si.name)
		log = self.log_of(si)
		self.assertEqual((log.status, log.retry_count, log.error_message), ("Queued", 0, None))
		self.assertEqual(self.enqueue.call_args.kwargs["log_name"], log.name)
		self.run_job(si)
		self.assertEqual(self.log_of(si).status, "Submitted")
		self.assertIn(si.uae_einvoice_uuid, self.log_of(si).asp_reference)

	def test_check_before_submit(self):
		si = w.make_invoice(w.CUSTOMER_ONBOARDED, [(w.ITEM_SERVICE, 1, 100)])
		cn = w.make_return(si, reason=None, submit=False)
		logs = frappe.db.count("UAE E-Invoice Log")
		self.assertEqual(api.check_before_submit(cn.name), ["Select a Credit Note Reason."])
		cn.uae_credit_reason = "DL8.61.1.D"
		cn.save()
		self.assertEqual(api.check_before_submit(cn.name), [])
		self.assertEqual(frappe.db.count("UAE E-Invoice Log"), logs)
		self.assertEqual(api.check_before_submit(si.name), [])  # already submitted
		cn.db_set("uae_credit_reason", None)
		self.configure(enabled=0)
		self.assertEqual(api.check_before_submit(cn.name), [])

	def test_resend_refused_when_in_flight_or_accepted(self):
		si = self.submit()
		self.run_job(si)
		with self.assertRaises(frappe.ValidationError):
			api.resend(si.name)  # Submitted
		jobs.poll_statuses()
		with self.assertRaises(frappe.ValidationError):
			api.resend(si.name)  # Accepted

	def test_resend_needs_manager_role(self):
		si = self.failed_invoice()
		frappe.set_user(ensure_user(ACCOUNTS_USER, ["Accounts User"]))
		with self.assertRaises(frappe.PermissionError):
			api.resend(si.name)
		self.assertFalse(api.get_status(si.name)["can_resend"])

	def test_send_invoice_submitted_before_enabling(self):
		self.configure(enabled=0)
		si = self.submit()
		self.configure(enabled=1)
		self.assertTrue(api.get_status(si.name)["can_send"])
		log_name = api.resend(si.name)
		si.reload()
		self.assertEqual((si.uae_einvoice_log, si.uae_einvoice_status), (log_name, "Queued"))

	def test_view_xml(self):
		si = self.submit()
		self.run_job(si)
		data = api.get_xml(sales_invoice=si.name)
		self.assertIn("<cbc:CustomizationID>urn:peppol:pint:billing-1@ae-1", data["xml"])
		self.assertTrue(data["validation"]["passed"])
		self.assertEqual(api.get_xml(log=si.uae_einvoice_log)["xml"], data["xml"])

	def test_view_xml_needs_read_permission(self):
		si = self.submit()
		self.run_job(si)
		if not frappe.db.exists("Role", "_UAE No Access"):
			frappe.get_doc({"doctype": "Role", "role_name": "_UAE No Access", "desk_access": 1}).insert()
		frappe.set_user(ensure_user("uae-no-access@example.com", ["_UAE No Access"]))
		with self.assertRaises(frappe.PermissionError):
			api.get_xml(sales_invoice=si.name)
