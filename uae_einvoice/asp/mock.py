"""Simulated ASP for development and tests.

Behaviour is chosen with ``AdapterConfig.options``:

- ``scenario``: default for every document. One of SCENARIOS below.
- ``overrides``: ``{document_number: scenario}`` for per-invoice behaviour in tests.
- ``accept_after_seconds``: for "delayed_accept", how long after submission the document
  stays Pending (default 60).
- ``fail_attempts``: for "flaky", how many submit() calls time out before one succeeds (default 2).

The outcome of "accept", "reject", "pending" and "delayed_accept" (including the
submission time) is encoded in the reference, so get_status() gives the same answer in
any worker process. The "flaky" attempt counter and the inbound queue live in process
memory, which is enough for tests but resets when a worker restarts.
"""

from __future__ import annotations

import threading
import time
from datetime import datetime

from uae_einvoice.asp.base import (
	ASPAuthError,
	ASPRequestError,
	ASPStatus,
	ASPTimeout,
	BaseASPAdapter,
	InboundDocument,
	StatusResult,
	SubmitResult,
)

SCENARIOS = ("accept", "reject", "pending", "delayed_accept", "timeout", "flaky", "auth_error")

# Rejection the mock returns. Quotes a real PINT AE rule that can apply to any invoice
# (the buyer's TRN format), so the UI shows realistic text.
MOCK_REJECTION = (
	"[ibr-132-ae] Buyer VAT identifier (IBT-048) should be a TRN and must be 15 digits, "
	"starting with 1, ending with 03 (simulated rejection by the mock ASP)"
)

_lock = threading.Lock()
_state: dict = {"submissions": {}, "attempts": {}, "inbound": {}, "acknowledged": set()}


def reset_mock_state() -> None:
	"""Clear in-memory state. Call from test setUp."""
	with _lock:
		_state["submissions"].clear()
		_state["attempts"].clear()
		_state["inbound"].clear()
		_state["acknowledged"].clear()


def queue_inbound(reference: str, xml: bytes) -> None:
	"""Make the mock 'receive' a document from another supplier."""
	with _lock:
		_state["inbound"][reference] = InboundDocument(
			reference=reference, xml=xml, received_at=datetime.now()
		)
		_state["acknowledged"].discard(reference)


class MockASPAdapter(BaseASPAdapter):
	name = "Mock"

	def _scenario(self, document_number: str) -> str:
		options = self.config.options or {}
		scenario = (
			(options.get("overrides") or {}).get(document_number) or options.get("scenario") or "accept"
		)
		if scenario not in SCENARIOS:
			raise ASPRequestError(
				f"Unknown mock scenario {scenario!r}; expected one of {', '.join(SCENARIOS)}"
			)
		return scenario

	def authenticate(self) -> None:
		if (self.config.options or {}).get("scenario") == "auth_error":
			raise ASPAuthError("Mock ASP rejected the credentials (scenario auth_error)")

	def submit(self, xml: bytes, *, uuid: str, document_number: str) -> SubmitResult:
		if not xml:
			raise ASPRequestError("Empty document")
		scenario = self._scenario(document_number)

		if scenario == "auth_error":
			raise ASPAuthError("Mock ASP rejected the credentials (scenario auth_error)")
		if scenario == "timeout":
			raise ASPTimeout(f"Mock ASP timed out submitting {document_number}")
		if scenario == "flaky":
			with _lock:
				attempts = _state["attempts"][uuid] = _state["attempts"].get(uuid, 0) + 1
			if attempts <= int((self.config.options or {}).get("fail_attempts", 2)):
				raise ASPTimeout(f"Mock ASP timed out submitting {document_number} (attempt {attempts})")
			scenario = "accept"

		with _lock:
			# Idempotent on uuid: a resubmission returns the original reference.
			existing = _state["submissions"].get(uuid)
			if existing:
				return SubmitResult(reference=existing, raw={"duplicate": True})
			reference = f"MOCK-{scenario.upper()}-{uuid}"
			if scenario == "delayed_accept":
				reference += f"-T{int(time.time())}"  # submission time, read by get_status()
			_state["submissions"][uuid] = reference
		return SubmitResult(reference=reference, raw={"duplicate": False, "scenario": scenario})

	def find_sent(self, xml: bytes, *, uuid: str, document_number: str) -> str | None:
		with _lock:
			reference = _state["submissions"].get(uuid)
		return None if (reference or "").startswith("MOCK-REJECT-") else reference

	def get_status(self, reference: str) -> StatusResult:
		if not reference.startswith("MOCK-"):
			raise ASPRequestError(f"Not a mock reference: {reference}")

		if reference.startswith("MOCK-REJECT-"):
			return StatusResult(reference, ASPStatus.REJECTED, [MOCK_REJECTION])
		if reference.startswith("MOCK-PENDING-"):
			return StatusResult(reference, ASPStatus.PENDING)
		if reference.startswith("MOCK-DELAYED_ACCEPT-"):
			_, _, stamp = reference.rpartition("-T")
			submitted_at = int(stamp) if stamp.isdigit() else 0  # references without a time: accept
			delay = float((self.config.options or {}).get("accept_after_seconds", 60))
			if time.time() < submitted_at + delay:
				return StatusResult(reference, ASPStatus.PENDING)
		return StatusResult(reference, ASPStatus.ACCEPTED, delivered=True)

	def fetch_inbound(self) -> list[InboundDocument]:
		with _lock:
			return [doc for ref, doc in _state["inbound"].items() if ref not in _state["acknowledged"]]

	def acknowledge(self, reference: str) -> None:
		with _lock:
			if reference not in _state["inbound"]:
				raise ASPRequestError(f"Unknown inbound reference: {reference}")
			_state["acknowledged"].add(reference)
