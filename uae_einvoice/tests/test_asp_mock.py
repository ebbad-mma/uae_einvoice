"""MockASPAdapter behaviour. Pure unit tests: no site needed."""

import unittest
from unittest.mock import patch

from uae_einvoice.asp.base import (
	AdapterConfig,
	ASPAuthError,
	ASPRequestError,
	ASPStatus,
	ASPTimeout,
	ASPTransientError,
	BaseASPAdapter,
)
from uae_einvoice.asp.mock import MockASPAdapter, queue_inbound, reset_mock_state

XML = b"<Invoice/>"


def adapter(**options) -> MockASPAdapter:
	return MockASPAdapter(AdapterConfig(options=options))


class TestMockAdapter(unittest.TestCase):
	def setUp(self):
		reset_mock_state()

	def test_is_a_base_adapter(self):
		self.assertTrue(issubclass(MockASPAdapter, BaseASPAdapter))

	def test_accept(self):
		a = adapter()
		a.authenticate()
		ref = a.submit(XML, uuid="u1", document_number="SINV-1").reference
		self.assertEqual(a.get_status(ref).status, ASPStatus.ACCEPTED)

	def test_reject_has_rule_message(self):
		a = adapter(scenario="reject")
		ref = a.submit(XML, uuid="u1", document_number="SINV-1").reference
		result = a.get_status(ref)
		self.assertEqual(result.status, ASPStatus.REJECTED)
		self.assertIn("ibr-", result.messages[0])

	def test_status_survives_a_new_process(self):
		"""Outcome is encoded in the reference, so a fresh adapter (another worker) agrees."""
		ref = adapter(scenario="reject").submit(XML, uuid="u1", document_number="SINV-1").reference
		reset_mock_state()
		self.assertEqual(adapter().get_status(ref).status, ASPStatus.REJECTED)

	def test_pending_then_accepted(self):
		a = adapter(scenario="delayed_accept", accept_after_seconds=60)
		with patch("uae_einvoice.asp.mock.time.time", return_value=1_000_000):
			ref = a.submit(XML, uuid="u1", document_number="SINV-1").reference
			self.assertEqual(a.get_status(ref).status, ASPStatus.PENDING)
		reset_mock_state()  # a different worker process
		with patch("uae_einvoice.asp.mock.time.time", return_value=1_000_059):
			self.assertEqual(
				adapter(scenario="accept", accept_after_seconds=60).get_status(ref).status, ASPStatus.PENDING
			)
		with patch("uae_einvoice.asp.mock.time.time", return_value=1_000_060):
			self.assertEqual(adapter(accept_after_seconds=60).get_status(ref).status, ASPStatus.ACCEPTED)

	def test_timeout_is_transient(self):
		with self.assertRaises(ASPTimeout) as ctx:
			adapter(scenario="timeout").submit(XML, uuid="u1", document_number="SINV-1")
		self.assertIsInstance(ctx.exception, ASPTransientError)

	def test_flaky_succeeds_after_retries(self):
		a = adapter(scenario="flaky", fail_attempts=2)
		for _ in range(2):
			with self.assertRaises(ASPTimeout):
				a.submit(XML, uuid="u1", document_number="SINV-1")
		ref = a.submit(XML, uuid="u1", document_number="SINV-1").reference
		self.assertEqual(a.get_status(ref).status, ASPStatus.ACCEPTED)

	def test_auth_error_is_not_transient(self):
		with self.assertRaises(ASPAuthError) as ctx:
			adapter(scenario="auth_error").authenticate()
		self.assertNotIsInstance(ctx.exception, ASPTransientError)

	def test_resubmit_same_uuid_is_idempotent(self):
		a = adapter()
		first = a.submit(XML, uuid="u1", document_number="SINV-1")
		second = a.submit(XML, uuid="u1", document_number="SINV-1")
		self.assertEqual(first.reference, second.reference)
		self.assertTrue(second.raw["duplicate"])

	def test_per_document_override(self):
		a = adapter(scenario="accept", overrides={"SINV-2": "reject"})
		ok = a.submit(XML, uuid="u1", document_number="SINV-1").reference
		bad = a.submit(XML, uuid="u2", document_number="SINV-2").reference
		self.assertEqual(a.get_status(ok).status, ASPStatus.ACCEPTED)
		self.assertEqual(a.get_status(bad).status, ASPStatus.REJECTED)

	def test_unknown_scenario(self):
		with self.assertRaises(ASPRequestError):
			adapter(scenario="explode").submit(XML, uuid="u1", document_number="SINV-1")

	def test_inbound_fetch_and_acknowledge(self):
		a = adapter()
		queue_inbound("IN-1", b"<Invoice>1</Invoice>")
		queue_inbound("IN-2", b"<Invoice>2</Invoice>")
		self.assertEqual({d.reference for d in a.fetch_inbound()}, {"IN-1", "IN-2"})
		a.acknowledge("IN-1")
		self.assertEqual([d.reference for d in a.fetch_inbound()], ["IN-2"])
		with self.assertRaises(ASPRequestError):
			a.acknowledge("IN-404")


class TestAdapterConfig(unittest.TestCase):
	def test_secrets_not_in_repr(self):
		config = AdapterConfig(client_secret="s3cr3t-A", api_key="s3cr3t-B", password="s3cr3t-C")
		text = repr(config) + str(config)
		for secret in ("s3cr3t-A", "s3cr3t-B", "s3cr3t-C"):
			self.assertNotIn(secret, text)
