"""Webhook for A-Cube status updates and received documents.

URL:    https://<site>/api/method/uae_einvoice.asp.acube_webhook.receive
Events: invoice.outbound, credit_note.outbound, invoice.inbound, credit_note.inbound
Auth:   type "header", key "X-ACube-Token", value = Webhook Token in UAE E-Invoice Settings.
        A-Cube's default key, Authorization, does not work: Frappe reads it as its own login.

An event is only a hint to look now. Its status is never trusted or stored: the background
job reads the document from A-Cube, so repeated, late or forged events cannot do harm.
Polling every 5 minutes continues and covers events that never arrive.
"""

from __future__ import annotations

import hmac

import frappe
from frappe import _

from uae_einvoice.asp.acube import CREDIT_NOTES, INVOICES, ACubeASPAdapter

SETTINGS = "UAE E-Invoice Settings"
LOG = "UAE E-Invoice Log"
TOKEN_HEADER = "X-ACube-Token"
# Event type -> (resource, name of the identifier in the payload)
OUTBOUND = {
	"invoice.outbound": (INVOICES, "invoiceUuid"),
	"credit_note.outbound": (CREDIT_NOTES, "creditNoteUuid"),
}
INBOUND = ("invoice.inbound", "credit_note.inbound")


@frappe.whitelist(allow_guest=True, methods=["POST"])  # nosemgrep: authenticated by the token
def receive():
	settings = frappe.get_cached_doc(SETTINGS)
	authorise(settings, frappe.get_request_header(TOKEN_HEADER))
	event = frappe.request.get_json(force=True, silent=True)
	return handle(event if isinstance(event, dict) else {}, settings)


def authorise(settings, token: str | None):
	expected = settings.get_password("webhook_token", raise_exception=False) or ""
	allowed = (
		settings.enabled
		and settings.asp_adapter == ACubeASPAdapter.name
		and expected
		and hmac.compare_digest(expected.encode(), (token or "").encode())
	)
	if not allowed:
		raise frappe.PermissionError(_("Not permitted"))


def handle(event: dict, settings) -> str:
	"""Queue the lookup for one event. Events that need nothing are answered normally, so
	that A-Cube does not send them again."""
	event_type = event.get("eventType")
	if event_type in OUTBOUND:
		resource, key = OUTBOUND[event_type]
		log_name = frappe.db.get_value(
			LOG,
			{"direction": "Outbound", "status": "Submitted", "asp_reference": f"{resource}/{event.get(key)}"},
		)
		if log_name:
			_enqueue("refresh_status", f"status::{log_name}", log_name=log_name)
			return "queued"
	elif event_type in INBOUND and settings.pull_inbound:
		_enqueue("pull_inbound", "inbound")
		return "queued"
	return "ignored"


def _enqueue(method: str, job: str, **kwargs):
	frappe.enqueue(
		f"uae_einvoice.asp.acube_webhook.{method}",
		queue="short",
		job_id=f"uae_einvoice::webhook::{job}",
		deduplicate=True,
		**kwargs,
	)


# Background jobs. They are queued by a guest request, so they switch to the user that the
# scheduler runs the same functions as.


def refresh_status(log_name: str):
	from uae_einvoice.einvoice import jobs

	frappe.set_user("Administrator")
	jobs.refresh_status(log_name)


def pull_inbound():
	from uae_einvoice.einvoice import inbound

	frappe.set_user("Administrator")
	inbound.pull_inbound()
