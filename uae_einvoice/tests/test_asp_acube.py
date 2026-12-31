"""A-Cube adapter against a fake A-Cube server. No request leaves the machine."""

import json
import unittest
from unittest.mock import patch

import requests

from uae_einvoice.asp import acube
from uae_einvoice.asp.acube import ACubeASPAdapter
from uae_einvoice.asp.base import (
	AdapterConfig,
	ASPAuthError,
	ASPRequestError,
	ASPStatus,
	ASPTimeout,
	ASPTransientError,
	Environment,
)

SANDBOX = "https://ae-sandbox.api.acubeapi.com"
UUID = "19e2c9a3-b000-4fb0-9bd5-a9c4ebda2358"
CBC = "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2"


def document(root="Invoice", uuid=UUID) -> bytes:
	return (
		f'<{root} xmlns="urn:oasis:names:specification:ubl:schema:xsd:{root}-2" xmlns:cbc="{CBC}">'
		f"<cbc:UUID>{uuid}</cbc:UUID></{root}>"
	).encode()


def response(status=200, body=None, content=None) -> requests.Response:
	r = requests.Response()
	r.status_code = status
	r._content = content if content is not None else json.dumps(body).encode()
	return r


class FakeServer:
	"""Answers from ``routes`` {(method, path): response, exception, or list used in turn}."""

	def __init__(self):
		self.calls = []
		self.logins = 0
		self.routes = {("GET", "invoices"): response(body=[]), ("GET", "credit-notes"): response(body=[])}

	def __call__(self, method, url, **kwargs):
		self.calls.append((method, url, kwargs))
		if url == acube.LOGIN_URL:
			self.logins += 1
			return self.routes.get("login", response(body={"token": f"token-{self.logins}"}))
		answer = self.routes[(method, url.split(".acubeapi.com/", 1)[1])]
		if isinstance(answer, list):
			answer = answer.pop(0)
		if isinstance(answer, Exception):
			raise answer
		return answer

	def made(self, method, path=""):
		return [c for c in self.calls if c[0] == method and c[1].endswith(path) and c[1] != acube.LOGIN_URL]


class MemoryStore(dict):
	def set(self, key, token, ttl_seconds):
		self[key] = token
		self.ttl = ttl_seconds

	def delete(self, key):
		self.pop(key, None)


class ACubeTestCase(unittest.TestCase):
	def setUp(self):
		self.server = FakeServer()
		patcher = patch.object(acube.requests, "request", self.server)
		patcher.start()
		self.addCleanup(patcher.stop)

	def adapter(self, **config) -> ACubeASPAdapter:
		return ACubeASPAdapter(AdapterConfig(**{"username": "me@example.com", "password": "pw", **config}))

	def submit(self, adapter=None, xml=None):
		return (adapter or self.adapter()).submit(xml or document(), uuid=UUID, document_number="SINV-1")


class TestConnection(ACubeTestCase):
	def test_login_names_the_environment(self):
		for environment, name in ((Environment.SANDBOX, "sandbox"), (Environment.PRODUCTION, "production")):
			self.adapter(environment=environment).authenticate()
			_method, url, kwargs = self.server.calls[-1]
			self.assertEqual(url, "https://common.api.acubeapi.com/login")
			request = requests.Request("POST", url, headers=kwargs["headers"], auth=kwargs["auth"]).prepare()
			self.assertEqual(request.headers["Content-Type"], "application/json")
			self.assertEqual(int(request.headers["Content-Length"]), len(request.body))
			self.assertEqual(
				json.loads(request.body), {"email": "me@example.com", "password": "pw", "environment": name}
			)

	def test_missing_credentials(self):
		with self.assertRaises(ASPAuthError):
			self.adapter(password="").authenticate()
		self.assertEqual(self.server.calls, [])

	def test_refused_login_is_not_retried(self):
		self.server.routes["login"] = response(401, {"message": "Invalid credentials."})
		with self.assertRaises(ASPAuthError) as ctx:
			self.adapter().authenticate()
		self.assertNotIsInstance(ctx.exception, ASPTransientError)

	def test_token_is_reused_until_credentials_change(self):
		store = MemoryStore()
		self.adapter(token_store=store).authenticate()
		self.adapter(token_store=store).authenticate()
		self.assertEqual(self.server.logins, 1)
		self.assertLess(store.ttl, 24 * 3600)
		self.adapter(token_store=store, password="new").authenticate()
		self.adapter(token_store=store, environment=Environment.PRODUCTION).authenticate()
		self.assertEqual(self.server.logins, 3)
		self.assertNotIn("pw", "".join(store))

	def test_expired_token_is_renewed_once(self):
		store = MemoryStore()
		self.server.routes[("GET", "invoices/x")] = [
			response(401, {}),
			response(body={"status": "processed"}),
		]
		result = self.adapter(token_store=store).get_status("invoices/x")
		self.assertEqual(result.status, ASPStatus.PENDING)
		self.assertEqual(self.server.logins, 2)
		self.assertEqual(list(store.values()), ["token-2"])

		self.server.routes[("GET", "invoices/x")] = response(401, {})
		with self.assertRaises(ASPAuthError):
			self.adapter(token_store=store).get_status("invoices/x")
		self.assertEqual(store, {})

	def test_base_urls(self):
		self.assertEqual(self.adapter().base_url, SANDBOX)
		self.assertEqual(
			self.adapter(environment=Environment.PRODUCTION).base_url, "https://ae.api.acubeapi.com"
		)
		self.assertEqual(self.adapter(base_url=SANDBOX + "/").base_url, SANDBOX)
		for wrong in (
			"http://ae-sandbox.api.acubeapi.com",  # not encrypted
			"https://acubeapi.com.example.org",  # not A-Cube
			"https://ae.api.acubeapi.com",  # production address in the sandbox environment
		):
			with self.assertRaises(ASPRequestError, msg=wrong):
				self.adapter(base_url=wrong).authenticate()
		self.assertEqual(self.server.calls, [])


class TestSubmit(ACubeTestCase):
	def test_invoice(self):
		self.server.routes[("POST", "invoices")] = response(201, {"uuid": "ac-1", "status": "processed"})
		result = self.submit()
		self.assertEqual(result.reference, "invoices/ac-1")
		_method, url, kwargs = self.server.made("POST")[0]
		self.assertEqual(url, f"{SANDBOX}/invoices")
		self.assertEqual(kwargs["data"], document())
		self.assertEqual(kwargs["headers"]["Content-Type"], "application/xml")
		request = kwargs["auth"](requests.Request("POST", url).prepare())
		self.assertEqual(request.headers["Authorization"], "Bearer token-1")

	def test_credit_note_uses_its_own_resource(self):
		self.server.routes[("POST", "credit-notes")] = response(201, {"uuid": "ac-2"})
		self.assertEqual(self.submit(xml=document("CreditNote")).reference, "credit-notes/ac-2")
		self.assertEqual(self.server.made("GET")[0][2]["params"]["creditNoteNumber"], "SINV-1")

	def test_sending_failed_counts_as_sent(self):
		"""A-Cube stored it and sends it again by itself."""
		self.server.routes[("POST", "invoices")] = response(201, {"uuid": "ac-1", "status": "sending_failed"})
		self.assertEqual(self.submit().reference, "invoices/ac-1")

	def test_validation_errors_are_all_listed(self):
		violations = [
			{"propertyPath": "ibr-1", "message": "First"},
			{"propertyPath": "", "message": "Second"},
		]
		self.server.routes[("POST", "invoices")] = response(422, {"violations": violations, "detail": "x"})
		with self.assertRaises(ASPRequestError) as ctx:
			self.submit()
		self.assertIn("ibr-1: First\nSecond", str(ctx.exception))

	def test_unknown_seller(self):
		self.server.routes[("POST", "invoices")] = response(404, {"detail": "Legal entity not found"})
		with self.assertRaisesRegex(ASPRequestError, "Legal entity not found.*onboarded"):
			self.submit()

	def test_error_types(self):
		for answer, expected in (
			(requests.ReadTimeout(), ASPTimeout),
			(requests.ConnectTimeout(), ASPTimeout),
			(requests.ConnectionError(), ASPTransientError),
			(response(429, {}), ASPTransientError),
			(response(503, content=b"<html>down</html>"), ASPTransientError),
			(response(403, {}), ASPAuthError),
			(response(400, {"detail": "bad"}), ASPRequestError),
			(response(302, {}), ASPRequestError),
		):
			self.server.routes[("POST", "invoices")] = answer
			with self.assertRaises(expected, msg=repr(answer)):
				self.submit()

	def test_not_a_ubl_document(self):
		for xml in (b"", b"no xml", b"<Order/>"):
			with self.assertRaises(ASPRequestError):
				self.adapter().submit(xml, uuid=UUID, document_number="SINV-1")
		self.assertEqual(self.server.made("POST"), [])


class TestNoDuplicates(ACubeTestCase):
	def held(self, *rows):
		self.server.routes[("GET", "invoices")] = response(
			body=[{"uuid": "ac-1", "invoiceNumber": "SINV-1", "status": "processed", **row} for row in rows]
		)
		self.server.routes[("POST", "invoices")] = response(201, {"uuid": "ac-new"})

	def test_answer_lost_on_the_first_attempt(self):
		self.server.routes[("POST", "invoices")] = requests.ReadTimeout()
		with self.assertRaises(ASPTimeout):
			self.submit()
		self.held({})
		self.server.routes[("GET", "invoices/ac-1/source")] = response(content=document())
		result = self.submit()
		self.assertEqual((result.reference, result.raw), ("invoices/ac-1", {"duplicate": True}))
		self.assertEqual(len(self.server.made("POST")), 1)  # only the attempt that timed out

	def test_find_sent_never_sends(self):
		self.held({})
		self.server.routes[("GET", "invoices/ac-1/source")] = response(content=document())
		self.assertEqual(
			self.adapter().find_sent(document(), uuid=UUID, document_number="SINV-1"), "invoices/ac-1"
		)
		self.assertEqual(self.server.made("POST"), [])

	def test_same_number_from_another_system(self):
		self.held({})
		self.server.routes[("GET", "invoices/ac-1/source")] = response(content=document(uuid="other"))
		self.assertEqual(self.submit().reference, "invoices/ac-new")

	def test_longer_number_and_rejected_copy_are_ignored(self):
		self.held({"invoiceNumber": "SINV-10"}, {"status": "rejected"})
		self.assertEqual(self.submit().reference, "invoices/ac-new")


class TestStatus(ACubeTestCase):
	def status(self, status, reporting=None, reference="invoices/ac-1"):
		self.server.routes[("GET", reference)] = response(
			body={"status": status, "reportingStatus": reporting}
		)
		return self.adapter().get_status(reference)

	def test_pending(self):
		for status in ("processed", "sending_failed", "delivered", "delivery_failed", "something_new", None):
			result = self.status(status, "accepted")
			self.assertEqual(result.status, ASPStatus.PENDING, status)
			self.assertEqual(bool(result.messages), status == "delivery_failed", status)

	def test_accepted_needs_the_fta_report(self):
		self.assertEqual(self.status("accepted", "accepted").status, ASPStatus.ACCEPTED)
		self.assertEqual(self.status("accepted", "pending").status, ASPStatus.PENDING)
		self.assertEqual(self.status("accepted", None).status, ASPStatus.PENDING)
		for reporting in ("rejected", "failed"):
			result = self.status("accepted", reporting)
			self.assertEqual(result.status, ASPStatus.REJECTED)
			self.assertIn("FTA", result.messages[0])
			self.assertTrue(result.delivered)  # the buyer has it, so it cannot be cancelled

	def test_rejection_reason(self):
		self.server.routes[("GET", "mls")] = response(body=[{"mlsCode": "RE", "reason": "Unknown buyer"}])
		result = self.status("rejected", reference="credit-notes/ac-2")
		self.assertEqual((result.status, result.messages), (ASPStatus.REJECTED, ["Unknown buyer"]))
		params = self.server.made("GET", "/mls")[0][2]["params"]
		self.assertEqual((params["creditNoteUuid"], params["mlsCode"]), ("ac-2", "RE"))

	def test_rejection_without_a_readable_reason(self):
		for answer in (response(body=[]), response(500, {})):
			self.server.routes[("GET", "mls")] = answer
			result = self.status("rejected")
			self.assertEqual((result.status, result.delivered), (ASPStatus.REJECTED, False))
			self.assertTrue(result.messages[0])

	def test_foreign_reference(self):
		for reference in ("MOCK-ACCEPT-1", "invoices/", "users/me"):
			with self.assertRaises(ASPRequestError):
				self.adapter().get_status(reference)


class TestInboundFetch(ACubeTestCase):
	def row(self, uuid, day=1):
		return {"uuid": uuid, "createdAt": f"2026-12-{day:02}T10:00:00+00:00"}

	def test_new_documents_oldest_first(self):
		self.server.routes[("GET", "invoices")] = response(body=[self.row("b", 3), self.row("known", 2)])
		self.server.routes[("GET", "credit-notes")] = response(body=[self.row("a", 1)])
		self.server.routes[("GET", "invoices/b/source")] = response(content=b"<b/>")
		self.server.routes[("GET", "credit-notes/a/source")] = response(content=b"<a/>")
		adapter = self.adapter(is_known_inbound=lambda reference: reference == "invoices/known")
		documents = adapter.fetch_inbound()
		self.assertEqual(
			[(d.reference, d.xml) for d in documents], [("credit-notes/a", b"<a/>"), ("invoices/b", b"<b/>")]
		)
		self.assertEqual(documents[0].received_at.day, 1)
		params = self.server.made("GET", "/invoices")[0][2]["params"]
		self.assertEqual(params["direction"], "incoming")
		self.assertIn("createdAt[gte]", params)
		adapter.acknowledge("invoices/b")  # no request, no error

	def test_all_pages_are_read(self):
		pages = [[self.row(f"p{i}") for i in range(acube.PAGE_SIZE)], [self.row("last")]]
		self.server.routes[("GET", "invoices")] = [response(body=page) for page in pages]
		self.server.routes[("GET", "invoices/last/source")] = response(content=b"<x/>")
		adapter = self.adapter(is_known_inbound=lambda reference: reference != "invoices/last")
		self.assertEqual([d.reference for d in adapter.fetch_inbound()], ["invoices/last"])

	def test_one_unreadable_document_does_not_block_the_rest(self):
		self.server.routes[("GET", "invoices")] = response(body=[self.row("bad", 1), self.row("good", 2)])
		self.server.routes[("GET", "invoices/bad/source")] = response(500, {})
		self.server.routes[("GET", "invoices/good/source")] = response(content=b"<x/>")
		self.assertEqual([d.reference for d in self.adapter().fetch_inbound()], ["invoices/good"])
		self.server.routes[("GET", "invoices")] = response(body=[self.row("bad", 1)])
		with self.assertRaises(ASPTransientError):
			self.adapter().fetch_inbound()
