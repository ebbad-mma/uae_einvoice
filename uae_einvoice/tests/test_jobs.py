"""Outbound flow with the mock ASP: queue on submit, process, retry, poll."""

from datetime import timedelta
from unittest.mock import patch

import frappe
from frappe.utils import now_datetime

from uae_einvoice.asp.mock import reset_mock_state
from uae_einvoice.compat import get_test_case_class
from uae_einvoice.einvoice import jobs
from uae_einvoice.tests import world as w

TestCase = get_test_case_class()
SETTINGS = "UAE E-Invoice Settings"
LOG = "UAE E-Invoice Log"


class JobsTestCase(TestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		w.setup_world()

	def setUp(self):
		reset_mock_state()
		self.configure(enabled=1, mock_scenario="Accept", max_retries=3)
		patcher = patch.object(jobs.frappe, "enqueue")
		self.enqueue = patcher.start()
		self.addCleanup(patcher.stop)
		commit = patch.object(jobs, "_commit")  # keep the test's data out of the database
		commit.start()
		self.addCleanup(commit.stop)
		self.addCleanup(self.configure, enabled=0)

	def configure(self, **values):
		settings = frappe.get_single(SETTINGS)
		settings.update(values)
		settings.save()

	def submit(self, customer=w.CUSTOMER_ONBOARDED, lines=((w.ITEM_SERVICE, 1, 100),)):
		si = w.make_invoice(customer, list(lines), submit=False)
		si.uae_einvoice_uuid = None  # assigned when queued
		si.save()
		si.submit()
		si.reload()
		return si

	def log_of(self, si):
		return frappe.get_doc(LOG, si.uae_einvoice_log)

	def run_job(self, si):
		jobs.process_log(si.uae_einvoice_log)
		si.reload()
		return self.log_of(si)


class TestQueueing(JobsTestCase):
	def test_submit_queues_after_commit(self):
		si = self.submit()
		log = self.log_of(si)
		self.assertEqual((log.status, si.uae_einvoice_status), ("Queued", "Queued"))
		self.assertTrue(si.uae_einvoice_uuid)
		self.assertEqual(log.uuid, si.uae_einvoice_uuid)
		kwargs = self.enqueue.call_args.kwargs
		self.assertTrue(kwargs["enqueue_after_commit"])
		self.assertEqual(kwargs["log_name"], log.name)
		self.assertEqual(kwargs["job_id"], f"uae_einvoice::{log.name}")

	def test_disabled_does_nothing(self):
		self.configure(enabled=0)
		si = self.submit()
		self.assertFalse(si.uae_einvoice_log)
		self.enqueue.assert_not_called()

	def test_consumer_is_not_applicable(self):
		frappe.db.set_value("Customer", w.CUSTOMER_NOT_ONBOARDED, "uae_einvoice_not_applicable", 1)
		frappe.clear_document_cache("Customer", w.CUSTOMER_NOT_ONBOARDED)
		try:
			si = self.submit(customer=w.CUSTOMER_NOT_ONBOARDED)
		finally:
			frappe.db.set_value("Customer", w.CUSTOMER_NOT_ONBOARDED, "uae_einvoice_not_applicable", 0)
			frappe.clear_document_cache("Customer", w.CUSTOMER_NOT_ONBOARDED)
		self.assertEqual(si.uae_einvoice_status, "Not Applicable")
		self.enqueue.assert_not_called()

	def test_queueing_error_does_not_block_submission(self):
		with patch.object(jobs, "queue_invoice", side_effect=RuntimeError("boom")):
			si = self.submit()
		self.assertEqual(si.docstatus, 1)


class TestProcessing(JobsTestCase):
	def test_accepted_flow(self):
		si = self.submit()
		log = self.run_job(si)
		self.assertEqual(log.status, "Submitted")
		self.assertTrue(log.asp_reference.startswith("MOCK-ACCEPT-"))
		self.assertTrue(log.validation_passed)
		self.assertTrue(log.xml_file and log.xml_sha256)
		self.assertEqual(si.uae_invoice_type_code, "380")
		self.assertTrue(si.uae_invoice_type_reason)

		jobs.poll_statuses()
		log.reload()
		si.reload()
		self.assertEqual((log.status, si.uae_einvoice_status), ("Accepted", "Accepted"))
		self.assertTrue(log.completed_at)

	def test_rejected(self):
		self.configure(mock_scenario="Reject")
		si = self.submit()
		self.run_job(si)
		jobs.poll_statuses()
		log = self.log_of(si)
		self.assertEqual(log.status, "Rejected")
		self.assertIn("ibr-132-ae", log.error_message)

	def test_pending_then_accepted(self):
		self.configure(mock_scenario="Delayed Accept", adapter_options='{"accept_after_seconds": 60}')
		self.addCleanup(self.configure, adapter_options=None)
		with patch("uae_einvoice.asp.mock.time.time", return_value=1_000_000):
			si = self.submit()
			self.run_job(si)
			jobs.poll_statuses()
			self.assertEqual(self.log_of(si).status, "Submitted")
		with patch("uae_einvoice.asp.mock.time.time", return_value=1_000_061):
			jobs.poll_statuses()
			self.assertEqual(self.log_of(si).status, "Accepted")

	def test_mapping_error_fails_without_retry(self):
		si = self.submit(lines=((w.ITEM_RCM_NO_GTIN, 1, 100),))
		log = self.run_job(si)
		self.assertEqual(log.status, "Failed")
		self.assertIn("GTIN", log.error_message)
		# Heading, then one "- " line per error (the Sales Invoice banner shows them as lines).
		lines = log.error_message.splitlines()
		self.assertTrue(lines[0].endswith(":"), lines)
		self.assertTrue(all(line.startswith("- ") for line in lines[1:]), lines)
		self.assertGreaterEqual(len(lines), 2, lines)
		self.assertFalse(log.next_retry_at)

	def test_auth_error_fails_without_retry(self):
		self.configure(mock_scenario="Auth Error")
		log = self.run_job(self.submit())
		self.assertEqual(log.status, "Failed")
		self.assertIn("ASPAuthError", log.error_message)
		self.assertEqual(log.retry_count, 0)

	def test_one_bad_log_does_not_stop_polling(self):
		bad, good = self.submit(), self.submit()
		self.run_job(bad)
		self.run_job(good)
		real_get_status = jobs.get_adapter().__class__.get_status

		def get_status(adapter, reference):
			if reference == self.log_of(bad).asp_reference:
				raise ValueError("corrupt reference")
			return real_get_status(adapter, reference)

		with patch("uae_einvoice.asp.mock.MockASPAdapter.get_status", get_status):
			jobs.poll_statuses()
		self.assertEqual((self.log_of(bad).status, self.log_of(good).status), ("Submitted", "Accepted"))

	def test_already_processed_log_is_skipped(self):
		si = self.submit()
		self.run_job(si)
		reference = self.log_of(si).asp_reference
		self.run_job(si)  # a duplicate job
		self.assertEqual(self.log_of(si).asp_reference, reference)

	def test_unexpected_error_fails_the_log(self):
		si = self.submit()
		with patch.object(jobs, "build", side_effect=KeyError("bug")):
			log = self.run_job(si)
		self.assertEqual(log.status, "Failed")
		self.assertIn("Error Log", log.error_message)


class TestRetries(JobsTestCase):
	def test_backoff(self):
		settings = frappe.get_single(SETTINGS)
		settings.update(
			{"retry_initial_delay_minutes": 5, "retry_backoff_factor": 2, "retry_max_delay_minutes": 30}
		)
		self.assertEqual([jobs.backoff_minutes(n, settings) for n in (1, 2, 3, 4, 5)], [5, 10, 20, 30, 30])

	def test_timeout_schedules_retry(self):
		self.configure(mock_scenario="Timeout")
		si = self.submit()
		before = now_datetime()
		log = self.run_job(si)
		self.assertEqual((log.status, log.retry_count), ("Queued", 1))
		self.assertGreaterEqual(log.next_retry_at, before + timedelta(minutes=4))
		self.assertIn("Attempt 1 failed", log.error_message)

	def test_gives_up_after_max_retries(self):
		self.configure(mock_scenario="Timeout", max_retries=2)
		si = self.submit()
		for _ in range(3):
			self.run_job(si)
		log = self.log_of(si)
		self.assertEqual((log.status, log.retry_count), ("Failed", 3))
		self.assertIn("Gave up after 3 attempts", log.error_message)

	def test_flaky_recovers_with_same_uuid(self):
		self.configure(mock_scenario="Flaky")
		si = self.submit()
		uuid = si.uae_einvoice_uuid
		for _ in range(3):
			self.run_job(si)
		log = self.log_of(si)
		self.assertEqual((log.status, log.retry_count), ("Submitted", 2))
		self.assertEqual(si.uae_einvoice_uuid, uuid)
		self.assertIn(uuid, log.asp_reference)

	def test_retry_due_enqueues_only_due_logs(self):
		self.configure(mock_scenario="Timeout")
		due, later = self.submit(), self.submit()
		self.run_job(due)
		self.run_job(later)
		frappe.db.set_value(LOG, due.uae_einvoice_log, "next_retry_at", now_datetime() - timedelta(minutes=1))
		self.enqueue.reset_mock()
		jobs.retry_due()
		enqueued = {c.kwargs["log_name"] for c in self.enqueue.call_args_list}
		self.assertIn(due.uae_einvoice_log, enqueued)
		self.assertNotIn(later.uae_einvoice_log, enqueued)

	def test_lost_job_is_requeued(self):
		si = self.submit()
		frappe.db.set_value(
			LOG, si.uae_einvoice_log, "modified", now_datetime() - timedelta(hours=1), update_modified=False
		)
		self.enqueue.reset_mock()
		jobs.retry_due()
		self.assertIn(si.uae_einvoice_log, {c.kwargs["log_name"] for c in self.enqueue.call_args_list})
