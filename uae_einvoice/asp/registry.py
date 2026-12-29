"""Resolve the ASP adapter chosen in UAE E-Invoice Settings."""

from __future__ import annotations

import json

import frappe
from frappe import _
from frappe.utils.password import decrypt, encrypt

from uae_einvoice.asp.base import AdapterConfig, BaseASPAdapter, Environment

SETTINGS = "UAE E-Invoice Settings"
LOG = "UAE E-Invoice Log"


class EncryptedTokenStore:
	"""ASP login tokens in the site's Redis cache, encrypted with the site's key."""

	PREFIX = "uae_einvoice_asp_token::"

	def get(self, key: str) -> str | None:
		stored = frappe.cache.get_value(self.PREFIX + key, expires=True)
		if not stored:
			return None
		try:
			return decrypt(stored)
		except Exception:  # the site's encryption key changed: log in again
			return None

	def set(self, key: str, token: str, ttl_seconds: int) -> None:
		frappe.cache.set_value(self.PREFIX + key, encrypt(token), expires_in_sec=ttl_seconds)

	def delete(self, key: str) -> None:
		frappe.cache.delete_value(self.PREFIX + key)


def is_known_inbound(reference: str) -> bool:
	return bool(frappe.db.exists(LOG, {"direction": "Inbound", "asp_reference": reference}))


def available_adapters() -> dict[str, str]:
	"""Adapter name -> dotted path, merged from every installed app's hooks."""
	# For dict hooks, get_hooks returns {name: [path from each app, in install order]}.
	# If two apps register the same name, the app installed last wins.
	hooks = frappe.get_hooks("uae_einvoice_asp_adapters") or {}
	return {name: paths[-1] for name, paths in hooks.items() if paths}


def get_adapter_class(name: str) -> type[BaseASPAdapter]:
	path = available_adapters().get(name)
	if not path:
		frappe.throw(_("ASP adapter {0} is not installed").format(frappe.bold(name)))
	cls = frappe.get_attr(path)
	if not (isinstance(cls, type) and issubclass(cls, BaseASPAdapter)):
		frappe.throw(_("{0} is not a BaseASPAdapter subclass").format(path))
	return cls


def build_config(settings=None) -> AdapterConfig:
	settings = settings or frappe.get_cached_doc(SETTINGS)

	def secret(fieldname: str) -> str:
		# Password fields are stored encrypted; get_password decrypts. Never log the result.
		return settings.get_password(fieldname, raise_exception=False) or ""

	options = {}
	if settings.asp_adapter == "Mock":
		options["scenario"] = (settings.mock_scenario or "accept").lower().replace(" ", "_")
	if settings.adapter_options:
		options.update(json.loads(settings.adapter_options))

	return AdapterConfig(
		environment=Environment(settings.environment or Environment.SANDBOX.value),
		base_url=settings.base_url or "",
		client_id=settings.client_id or "",
		username=settings.username or "",
		timeout_seconds=float(settings.timeout_seconds or 30),
		client_secret=secret("client_secret"),
		api_key=secret("api_key"),
		password=secret("password"),
		options=options,
		token_store=EncryptedTokenStore(),
		is_known_inbound=is_known_inbound,
	)


def get_adapter(settings=None) -> BaseASPAdapter:
	settings = settings or frappe.get_cached_doc(SETTINGS)
	if not settings.asp_adapter:
		frappe.throw(_("Select an ASP adapter in {0}").format(SETTINGS))
	return get_adapter_class(settings.asp_adapter)(build_config(settings))
