"""Interface every ASP adapter implements.

This module does not import frappe. Adapters receive a plain AdapterConfig and
return plain result objects, so they can be unit-tested without a site, and the
calling code (jobs, log) owns all database writes.
"""

from __future__ import annotations

import enum
from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol


class Environment(str, enum.Enum):
	SANDBOX = "Sandbox"
	PRODUCTION = "Production"


class TokenStore(Protocol):
	"""Keeps a login token between background jobs. Implementations must store it encrypted."""

	def get(self, key: str) -> str | None: ...

	def set(self, key: str, token: str, ttl_seconds: int) -> None: ...

	def delete(self, key: str) -> None: ...


@dataclass(frozen=True)
class AdapterConfig:
	"""Settings an adapter needs. Secret fields are excluded from repr() so a
	logged config, or a traceback that prints it, never shows them."""

	environment: Environment = Environment.SANDBOX
	base_url: str = ""
	client_id: str = ""
	username: str = ""
	timeout_seconds: float = 30.0
	client_secret: str = field(default="", repr=False)
	api_key: str = field(default="", repr=False)
	password: str = field(default="", repr=False)
	# Adapter-specific, non-secret options (for example the mock's behaviour).
	options: dict = field(default_factory=dict)
	# Services from the calling code. Optional: an adapter must also work without them.
	token_store: TokenStore | None = field(default=None, repr=False, compare=False)
	# True when a received document is already stored, for ASPs without an acknowledge call.
	is_known_inbound: Callable[[str], bool] | None = field(default=None, repr=False, compare=False)


class ASPStatus(str, enum.Enum):
	"""Outcome reported by the ASP for a submitted document."""

	PENDING = "Pending"  # received, not yet validated or delivered
	ACCEPTED = "Accepted"  # validated, delivered (corner 3) and reported (corner 5)
	REJECTED = "Rejected"  # failed validation at the ASP or the receiving side


@dataclass(frozen=True)
class SubmitResult:
	reference: str  # the ASP's identifier for this submission
	raw: dict = field(default_factory=dict)  # response body, for the log (no secrets)


@dataclass(frozen=True)
class StatusResult:
	reference: str
	status: ASPStatus
	messages: list[str] = field(default_factory=list)
	raw: dict = field(default_factory=dict)
	# The buyer has the document, also when a later step such as tax reporting failed.
	delivered: bool = False


@dataclass(frozen=True)
class InboundDocument:
	reference: str
	xml: bytes
	received_at: datetime | None = None
	raw: dict = field(default_factory=dict)


class ASPError(Exception):
	"""Base class. Not retryable unless it is an ASPTransientError."""


class ASPTransientError(ASPError):
	"""Temporary failure (timeout, 5xx, rate limit). The job retries with backoff."""


class ASPTimeout(ASPTransientError):
	pass


class ASPAuthError(ASPError):
	"""Credentials rejected. Retrying will not help until Settings are fixed."""


class ASPRequestError(ASPError):
	"""The ASP refused the request itself (malformed, duplicate with different content, ...)."""


class BaseASPAdapter(ABC):
	"""One instance per job run. Implementations must be safe to call submit() again
	with the same uuid after a timeout: the ASP should return the original reference
	instead of creating a second document."""

	#: Name shown in Settings and stored on the log.
	name: str = ""

	def __init__(self, config: AdapterConfig):
		self.config = config

	@abstractmethod
	def authenticate(self) -> None:
		"""Obtain or refresh a session/token. Raise ASPAuthError on bad credentials."""

	@abstractmethod
	def submit(self, xml: bytes, *, uuid: str, document_number: str) -> SubmitResult:
		"""Send one PINT AE invoice or credit note. ``uuid`` is BTAE-07 and is stable
		across retries, so adapters can pass it as an idempotency key."""

	def find_sent(self, xml: bytes, *, uuid: str, document_number: str) -> str | None:
		"""Reference of a copy the ASP already holds, for example because its answer to submit()
		was lost. Used before a document that may have been sent is cancelled. Rejected copies
		do not count. The default, None, is for ASPs that cannot look this up."""
		return None

	@abstractmethod
	def get_status(self, reference: str) -> StatusResult:
		"""Current status of a submitted document."""

	@abstractmethod
	def fetch_inbound(self) -> list[InboundDocument]:
		"""Documents received for us that have not been acknowledged yet."""

	@abstractmethod
	def acknowledge(self, reference: str) -> None:
		"""Mark an inbound document as received, so fetch_inbound() stops returning it."""
