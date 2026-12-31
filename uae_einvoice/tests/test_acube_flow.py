"""A-Cube through the app: settings, sending, polling, webhooks. Uses the fake server."""

from unittest.mock import patch

import frappe
import requests

from uae_einvoice.asp import acube, acube_webhook
from uae_einvoice.asp.registry import EncryptedTokenStore, get_adapter
from uae_einvoice.einvoice import inbound, jobs
from uae_einvoice.tests.test_asp_acube import FakeServer, response
from uae_einvoice.tests.test_jobs import LOG, SETTINGS, JobsTestCase

WEBHOOK_TOKEN = "test-webhook-token-0123456789"
PASSWORD = "test-acube-pw-1"


class TestACubeFlow(JobsTestCase):
	def setUp(self):
		super().setUp()
		self.configure(
			asp_adapter="A-Cube",
			environment="Sandbox",
			base_url=None,
			username="me@example.com",
			password=PASSWORD,
			webhook_token=WEBHOOK_TOKEN,
			pull_inbound=0,
		)
		self.addCleanup(
			self.configure,
			asp_adapter="Mock",
			username=None,
			password=None,
			webhook_token=None,
			pull_inbound=0,
		)
		self.server = FakeServer()
		patcher = patch.object(acube.requests, "request", self.server)
		patcher.start()
		self.addCleanup(patcher.stop)
		self.forget_token()
		self.addCleanup(self.forget_token)

	def forget_token(self):
		adapter = get_adapter(frappe.get_single(SETTINGS))
		if isinstance(adapter, acube.ACubeASPAdapter):
			EncryptedTokenStore().delete(adapter._token_key())

	def sent(self):
		self.uuid = frappe.generate_hash(length=12)
		self.server.routes[("POST", "invoices")] = response(201, {"uuid": self.uuid, "status": "processed"})
		si = self.submit()
		return si, self.run_job(si)

	def test_send_and_poll(self):
		si, log = self.sent()
		self.assertEqual((log.status, log.asp_reference), ("Submitted", f"invoices/{self.uuid}"))
		self.assertEqual(log.asp_adapter, "A-Cube")
		self.server.routes[("GET", f"invoices/{self.uuid}")] = response(
			body={"status": "accepted", "reportingStatus": "accepted"}
		)
		jobs.poll_statuses()
		si.reload()
		self.assertEqual(si.uae_einvoice_status, "Accepted")
		self.assertEqual(self.server.logins, 1)  # one token for the send and the poll

	def test_undelivered_is_explained_until_delivered(self):
		si, log = self.sent()
		document = ("GET", f"invoices/{self.uuid}")
		for status, note in (("delivery_failed", "customer's TIN"), ("delivered", "Waiting for")):
			self.server.routes[document] = response(body={"status": status, "reportingStatus": "accepted"})
			jobs.poll_statuses()
			log.reload()
			self.assertEqual(log.status, "Submitted")
			self.assertIn(note, log.asp_status_message)

	def test_timeout_is_retried_and_validation_error_is_not(self):
		self.server.routes[("POST", "invoices")] = requests.ReadTimeout()
		log = self.run_job(self.submit())
		self.assertEqual((log.status, log.retry_count), ("Queued", 1))
		self.server.routes[("POST", "invoices")] = response(422, {"violations": [{"message": "Bad TRN"}]})
		log = self.run_job(self.submit())
		self.assertEqual(log.status, "Failed")
		self.assertIn("Bad TRN", log.error_message)

	def test_token_is_stored_encrypted(self):
		store = EncryptedTokenStore()
		store.set("test", "plain-token", 60)
		self.addCleanup(store.delete, "test")
		self.assertEqual(store.get("test"), "plain-token")
		self.assertNotIn("plain-token", str(frappe.cache.get_value(store.PREFIX + "test", expires=True)))

	def test_secrets_stay_out_of_the_error_log(self):
		"""Frappe's Error Log prints local variables, so check what a network failure leaves."""
		adapter = get_adapter(frappe.get_single(SETTINGS))
		adapter._auth = acube._BearerAuth("secret-bearer")
		with (
			patch.object(acube.requests, "request", requests.api.request),
			patch("requests.adapters.HTTPAdapter.send", side_effect=requests.ConnectionError("down")),
		):
			for call in (lambda: adapter._request("GET", "invoices/x"), adapter._login):
				try:
					call()
					self.fail("expected an error")
				except acube.ASPTransientError:
					text = frappe.log_error(title="A-Cube secrets test").error
				self.assertIn("Could not connect to A-Cube", text)
				for secret in ("secret-bearer", PASSWORD, WEBHOOK_TOKEN):
					self.assertNotIn(secret, text)

	# Webhook

	def event(self, event_type="invoice.outbound", key="invoiceUuid", uuid=None, status="accepted"):
		self.enqueue.reset_mock()
		payload = {"eventId": "e1", "eventType": event_type, "status": status, key: uuid or self.uuid}
		return acube_webhook.handle(payload, frappe.get_single(SETTINGS))

	def test_webhook_token(self):
		settings = frappe.get_single(SETTINGS)
		acube_webhook.authorise(settings, WEBHOOK_TOKEN)
		for wrong in (None, "", "wrong", WEBHOOK_TOKEN + "x", "é"):
			with self.assertRaises(frappe.PermissionError):
				acube_webhook.authorise(settings, wrong)
		for values in ({"enabled": 0}, {"asp_adapter": "Mock", "enabled": 1}):
			self.configure(**values)
			with self.assertRaises(frappe.PermissionError):
				acube_webhook.authorise(frappe.get_single(SETTINGS), WEBHOOK_TOKEN)

	def test_webhook_closed_without_a_token(self):
		self.configure(webhook_token=None)
		for token in (None, ""):
			with self.assertRaises(frappe.PermissionError):
				acube_webhook.authorise(frappe.get_single(SETTINGS), token)

	def test_short_webhook_token_is_refused(self):
		with self.assertRaises(frappe.ValidationError):
			self.configure(webhook_token="short")

	def test_outbound_event_reads_the_status_from_acube(self):
		si, log = self.sent()
		self.assertEqual(self.event(status="accepted"), "queued")
		self.assertEqual(self.enqueue.call_args.kwargs["log_name"], log.name)
		# The event claimed "accepted"; A-Cube itself says "delivered", and that counts.
		self.server.routes[("GET", f"invoices/{self.uuid}")] = response(body={"status": "delivered"})
		acube_webhook.refresh_status(log.name)
		self.assertEqual(self.log_of(si).status, "Submitted")
		self.server.routes[("GET", f"invoices/{self.uuid}")] = response(body={"status": "rejected"})
		self.server.routes[("GET", "mls")] = response(body=[{"reason": "Unknown buyer"}])
		acube_webhook.refresh_status(log.name)
		log.reload()
		self.assertEqual((log.status, log.error_message), ("Rejected", "Unknown buyer"))
		self.assertEqual(self.event(), "ignored")  # final already

	def test_events_that_need_nothing(self):
		self.sent()
		self.assertEqual(self.event(uuid="unknown"), "ignored")
		self.assertEqual(self.event("credit_note.outbound", "creditNoteUuid"), "ignored")  # other resource
		self.assertEqual(self.event("legal_entity.synchronized"), "ignored")
		self.assertEqual(self.event("invoice.inbound"), "ignored")  # receiving is switched off
		self.assertEqual(acube_webhook.handle({}, frappe.get_single(SETTINGS)), "ignored")
		self.enqueue.assert_not_called()

	def test_inbound_event_queues_a_pull(self):
		self.configure(pull_inbound=1)
		self.assertEqual(self.event("invoice.inbound", uuid="in-1"), "queued")
		self.assertTrue(self.enqueue.call_args.args[0].endswith("acube_webhook.pull_inbound"))

	def test_stored_document_is_not_downloaded_again(self):
		reference = f"invoices/{frappe.generate_hash(length=12)}"
		inbound.receive(reference, b"<Invoice/>")
		self.server.routes[("GET", "invoices")] = response(body=[{"uuid": reference.split("/")[1]}])
		self.assertEqual(get_adapter(frappe.get_single(SETTINGS)).fetch_inbound(), [])
		self.assertEqual(self.server.made("GET", "/source"), [])
		self.assertEqual(frappe.db.count(LOG, {"asp_reference": reference}), 1)
