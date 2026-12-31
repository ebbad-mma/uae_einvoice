"""A-Cube (acubeapi.com) adapter for the UAE.

Written against the public docs at https://docs.acubeapi.com/documentation/gov-ae/
(read 2026-12-29). Points that shaped it:

- One login service for both environments; the token is bound to the environment and lasts
  24 hours. A-Cube asks for one login a day, so the token is kept in ``config.token_store``.
- Invoices and credit notes are separate resources. The reference stored on the log is the
  resource path ("invoices/<uuid>"), so a status lookup knows which one to ask.
- The docs do not say what happens when the same document is posted twice, so submit()
  first looks for an earlier copy (same number and same BTAE-07 UUID).
- ``status`` covers the Peppol exchange only. Reporting to the FTA is ``reportingStatus``.
  A document counts as accepted only when both have succeeded.
- There is no "acknowledge" call for received documents. ``config.is_known_inbound`` tells
  which ones are already stored.
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

import requests
from lxml import etree

from uae_einvoice.asp.base import (
	ASPAuthError,
	ASPError,
	ASPRequestError,
	ASPStatus,
	ASPTimeout,
	ASPTransientError,
	BaseASPAdapter,
	Environment,
	InboundDocument,
	StatusResult,
	SubmitResult,
)

LOGIN_URL = "https://common.api.acubeapi.com/login"
BASE_URLS = {
	Environment.SANDBOX: "https://ae-sandbox.api.acubeapi.com",
	Environment.PRODUCTION: "https://ae.api.acubeapi.com",
}
INVOICES = "invoices"
CREDIT_NOTES = "credit-notes"
RESOURCES = (INVOICES, CREDIT_NOTES)
NUMBER_FIELD = {INVOICES: "invoiceNumber", CREDIT_NOTES: "creditNoteNumber"}
MLS_FILTER = {INVOICES: "invoiceUuid", CREDIT_NOTES: "creditNoteUuid"}

TOKEN_TTL_SECONDS = 23 * 3600  # valid for 24 hours; renewed a little early
PAGE_SIZE = 100
MAX_PAGES = 50
INBOUND_BATCH = 50
INBOUND_LOOKBACK_DAYS = 30
TRANSIENT_CODES = (408, 425, 429)
UBL_CBC = "{urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2}"

# Not final: A-Cube repeats the delivery itself. A wrong or unregistered buyer TIN ends here.
UNDELIVERED = (
	"A-Cube could not deliver this e-invoice to the customer's provider. It keeps trying, so do not "
	"send it again. Check that the customer's TIN is right and that they are registered for e-invoicing"
)


class _BearerAuth(requests.auth.AuthBase):
	"""Keeps the token out of the headers dict, which tracebacks can print."""

	def __init__(self, token: str):
		self._token = token

	def __call__(self, request):
		request.headers["Authorization"] = f"Bearer {self._token}"
		return request


class _LoginBody(requests.auth.AuthBase):
	"""Adds the login body when the request is prepared, for the same reason: Frappe's Error
	Log prints local variables, and the password must not be one of them."""

	def __init__(self, config):
		self._config = config

	def __call__(self, request):
		request.prepare_body(
			None,
			None,
			json={
				"email": self._config.username,
				"password": self._config.password,
				"environment": self._config.environment.value.lower(),
			},
		)
		return request


class ACubeASPAdapter(BaseASPAdapter):
	name = "A-Cube"

	def __init__(self, config):
		super().__init__(config)
		self._auth: _BearerAuth | None = None

	# Connection -------------------------------------------------------------------------

	@property
	def base_url(self) -> str:
		"""The URL from Settings, else A-Cube's own URL for the chosen environment."""
		url = (self.config.base_url or "").strip().rstrip("/")
		if not url:
			return BASE_URLS[self.config.environment]
		parts = urlsplit(url)
		host = parts.hostname or ""
		# The bearer token goes to this host, so only A-Cube over HTTPS is acceptable.
		if parts.scheme != "https" or not host.endswith(".acubeapi.com"):
			raise ASPRequestError(
				f"Base URL {url} is not an A-Cube address. Leave it empty to use {BASE_URLS[self.config.environment]}"
			)
		other = next(env for env in BASE_URLS if env != self.config.environment)
		if host == urlsplit(BASE_URLS[other]).hostname:
			raise ASPRequestError(
				f"Base URL {url} is A-Cube's {other.value} address, but Environment is "
				f"{self.config.environment.value}"
			)
		return url

	def _token_key(self) -> str:
		"""Changes with the credentials, so a new password never reuses an old token."""
		parts = (self.config.environment.value, self.config.username, self.config.password)
		return "acube:" + hashlib.sha256("\0".join(parts).encode()).hexdigest()

	def authenticate(self) -> None:
		if not (self.config.username and self.config.password):
			raise ASPAuthError(
				"Enter your A-Cube email in Username and your A-Cube password in Password "
				"(UAE E-Invoice Settings)"
			)
		_ = self.base_url  # fail on a wrong URL before sending anything
		store = self.config.token_store
		token = store.get(self._token_key()) if store is not None else None
		if not token:
			token = self._login()
			if store is not None:
				store.set(self._token_key(), token, TOKEN_TTL_SECONDS)
		self._auth = _BearerAuth(token)

	def _login(self) -> str:
		response = self._http(
			"POST",
			LOGIN_URL,
			auth=_LoginBody(self.config),
			headers={"Accept": "application/json", "Content-Type": "application/json"},
		)
		if response.status_code in (400, 401, 403):
			raise ASPAuthError(f"A-Cube refused the login (HTTP {response.status_code})")
		self._raise_for_status(response)
		token = self._json(response, dict).get("token")
		if not token:
			raise ASPError("A-Cube's login response contains no token")
		return token

	def _forget_token(self) -> None:
		self._auth = None
		if self.config.token_store is not None:
			self.config.token_store.delete(self._token_key())

	def _http(self, method: str, url: str, **kwargs) -> requests.Response:
		"""One HTTP request; network failures become ASPErrors. They are raised outside the
		except block so that request internals (body, headers) are not chained into tracebacks."""
		failure: ASPError
		try:
			return requests.request(
				method, url, timeout=self.config.timeout_seconds, allow_redirects=False, **kwargs
			)
		except requests.Timeout:
			failure = ASPTimeout("A-Cube did not answer in time")
		except requests.ConnectionError:
			failure = ASPTransientError("Could not connect to A-Cube")
		except requests.RequestException as e:
			failure = ASPRequestError(f"Request to A-Cube failed: {type(e).__name__}")
		raise failure

	def _request(self, method: str, path: str, **kwargs) -> requests.Response:
		"""Authenticated API call. An expired or revoked token is renewed once."""
		if not self._auth:
			self.authenticate()
		url = f"{self.base_url}/{path}"
		response = self._http(method, url, auth=self._auth, **kwargs)
		if response.status_code == 401:
			self._forget_token()
			self.authenticate()
			response = self._http(method, url, auth=self._auth, **kwargs)
		self._raise_for_status(response)
		return response

	def _raise_for_status(self, response: requests.Response) -> None:
		code = response.status_code
		if 200 <= code < 300:
			return
		detail = _problem(response)
		message = f"A-Cube answered HTTP {code}" + (f": {detail}" if detail else "")
		if code == 401:
			self._forget_token()
			raise ASPAuthError(message)
		if code == 403:
			raise ASPAuthError(f"{message}. Check that this account has access to A-Cube's UAE API")
		if code >= 500 or code in TRANSIENT_CODES:
			raise ASPTransientError(message)
		raise ASPRequestError(message)

	@staticmethod
	def _json(response: requests.Response, expected: type):
		try:
			data = response.json()
		except ValueError:
			data = None
		if not isinstance(data, expected):
			raise ASPTransientError("A-Cube's answer could not be read")
		return data

	def _list(self, path: str, params: dict) -> list[dict]:
		"""Every page of a collection."""
		rows: list[dict] = []
		for page in range(1, MAX_PAGES + 1):
			response = self._request(
				"GET",
				path,
				params={**params, "page": page, "itemsPerPage": PAGE_SIZE},
				headers={"Accept": "application/json"},
			)
			batch = self._json(response, list)
			rows.extend(batch)
			if len(batch) < PAGE_SIZE:
				break
		return rows

	def _source(self, reference: str) -> bytes:
		return self._request("GET", f"{reference}/source", headers={"Accept": "application/xml"}).content

	# Sending ----------------------------------------------------------------------------

	def submit(self, xml: bytes, *, uuid: str, document_number: str) -> SubmitResult:
		resource = _resource_of(xml)
		existing = self.find_sent(xml, uuid=uuid, document_number=document_number)
		if existing:
			return SubmitResult(reference=existing, raw={"duplicate": True})

		try:
			response = self._request(
				"POST",
				resource,
				data=xml,
				headers={"Content-Type": "application/xml", "Accept": "application/json"},
			)
		except ASPRequestError as e:
			if "HTTP 404" not in str(e):
				raise
			raise ASPRequestError(
				f"{e}. The seller's TIN must be an onboarded legal entity in this A-Cube environment"
			) from None
		data = self._json(response, dict)
		if not data.get("uuid"):
			raise ASPTransientError("A-Cube accepted the document but returned no identifier")
		# "sending_failed" is not an error: A-Cube stored the document and resends it itself.
		return SubmitResult(
			reference=f"{resource}/{data['uuid']}", raw={"duplicate": False, "status": data.get("status")}
		)

	def find_sent(self, xml: bytes, *, uuid: str, document_number: str) -> str | None:
		"""A copy of this document that A-Cube already holds, for example because the answer
		to an earlier attempt was lost. Rejected copies do not count: they are sent anew."""
		resource = _resource_of(xml)
		number_field = NUMBER_FIELD[resource]
		# The filter also matches part of a number, so compare the whole number here.
		for row in self._list(resource, {"direction": "outgoing", number_field: document_number}):
			if row.get(number_field) != document_number or row.get("status") in ("rejected", "draft"):
				continue
			if _document_uuid(self._source(f"{resource}/{row['uuid']}")) == uuid.lower():
				return f"{resource}/{row['uuid']}"
		return None

	def get_status(self, reference: str) -> StatusResult:
		resource, _, document = reference.partition("/")
		if resource not in RESOURCES or not document:
			raise ASPRequestError(f"Not an A-Cube reference: {reference}")
		data = self._json(self._request("GET", reference, headers={"Accept": "application/json"}), dict)
		status = data.get("status")
		reporting = data.get("reportingStatus")

		if status == "rejected":
			return StatusResult(
				reference, ASPStatus.REJECTED, [self._rejection_reason(resource, document)], data
			)
		if status == "accepted":
			if reporting == "accepted":
				return StatusResult(
					reference, ASPStatus.ACCEPTED, ["Accepted by A-Cube and reported to the FTA"], data, True
				)
			if reporting in ("rejected", "failed"):
				problem = (
					"was rejected by the FTA" if reporting == "rejected" else "got no answer from the FTA"
				)
				return StatusResult(
					reference,
					ASPStatus.REJECTED,
					[
						f"The document was delivered, but its tax report {problem}. "
						"Do not issue it again; see the document in the A-Cube dashboard or ask A-Cube support. "
						"Once it is solved, Resend checks the status again without sending a second copy"
					],
					data,
					True,
				)
		messages = [UNDELIVERED] if status == "delivery_failed" else []
		return StatusResult(reference, ASPStatus.PENDING, messages, data, status == "accepted")

	def _rejection_reason(self, resource: str, document: str) -> str:
		"""The document itself carries no reason; it is on the Message Level Status."""
		fallback = "Rejected by the recipient's provider (A-Cube gave no reason)"
		try:
			rows = self._list(
				"mls", {MLS_FILTER[resource]: document, "direction": "incoming", "mlsCode": "RE"}
			)
		except ASPError:
			return "Rejected by the recipient's provider (the reason could not be read from A-Cube)"
		return next((row["reason"] for row in rows if row.get("reason")), fallback)

	# Receiving --------------------------------------------------------------------------

	def fetch_inbound(self) -> list[InboundDocument]:
		options = self.config.options or {}
		days = int(options.get("inbound_lookback_days") or INBOUND_LOOKBACK_DAYS)
		since = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%d")
		is_known = self.config.is_known_inbound or (lambda reference: False)

		new = []
		for resource in RESOURCES:
			for row in self._list(resource, {"direction": "incoming", "createdAt[gte]": since}):
				reference = f"{resource}/{row['uuid']}"
				if not is_known(reference):
					new.append((row.get("createdAt") or "", reference, row))
		new.sort(key=lambda item: item[:2])  # oldest first

		documents, failure = [], None
		for created_at, reference, row in new[:INBOUND_BATCH]:
			try:
				xml = self._source(reference)
			except ASPError as e:
				failure = e  # one unreadable document must not hold back the others
				continue
			documents.append(InboundDocument(reference, xml, _parse_time(created_at), row))
		if failure and not documents:
			raise failure
		return documents

	def acknowledge(self, reference: str) -> None:
		"""Nothing to tell A-Cube; stored documents are skipped through is_known_inbound."""


# Helpers --------------------------------------------------------------------------------


def _parse_xml(xml: bytes):
	return etree.fromstring(xml, etree.XMLParser(resolve_entities=False, no_network=True))


def _resource_of(xml: bytes) -> str:
	try:
		root = etree.QName(_parse_xml(xml)).localname
	except (etree.XMLSyntaxError, ValueError):
		root = None
	resource = {"Invoice": INVOICES, "CreditNote": CREDIT_NOTES}.get(root)
	if not resource:
		raise ASPRequestError("The document is neither a UBL Invoice nor a UBL CreditNote")
	return resource


def _document_uuid(xml: bytes) -> str | None:
	try:
		value = _parse_xml(xml).findtext(f"{UBL_CBC}UUID")
	except (etree.XMLSyntaxError, ValueError):
		return None
	return value.strip().lower() if value else None


def _parse_time(value: str) -> datetime | None:
	try:
		return datetime.fromisoformat(value.replace("Z", "+00:00"))
	except ValueError:
		return None


def _problem(response: requests.Response) -> str:
	"""Readable text from A-Cube's error body: every validation error, else the detail."""
	try:
		data = response.json()
	except ValueError:
		return ""
	if not isinstance(data, dict):
		return ""
	violations = [v for v in data.get("violations") or [] if isinstance(v, dict) and v.get("message")]
	if violations:
		return "\n".join(
			f"{v['propertyPath']}: {v['message']}" if v.get("propertyPath") else v["message"]
			for v in violations
		)
	return str(data.get("detail") or data.get("title") or data.get("message") or "")
