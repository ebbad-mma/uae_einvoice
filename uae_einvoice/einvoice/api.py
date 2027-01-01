"""Whitelisted methods used by the Sales Invoice and log forms."""

from __future__ import annotations

import json

import frappe
from frappe import _

from uae_einvoice.einvoice import jobs

LOG = "UAE E-Invoice Log"
MANAGER_ROLES = ("System Manager", "Accounts Manager", "E-Invoice Manager")
# Resend is refused while a document is in flight or once it has been accepted.
RESENDABLE = ("Failed", "Rejected")


def require_manager():
	"""Like frappe.only_for, which skips its check while tests run on v15 (not on v16);
	this behaves the same on both versions and under test."""
	if frappe.session.user != "Administrator" and not set(MANAGER_ROLES) & set(frappe.get_roles()):
		raise frappe.PermissionError(_("Only an Accounts Manager or E-Invoice Manager can do this."))


def has_app_permission() -> bool:
	"""Shows the app's tile on the apps screen (hooks: add_to_apps_screen)."""
	return frappe.session.user == "Administrator" or bool(
		{*MANAGER_ROLES, "Accounts User"} & set(frappe.get_roles())
	)


def can_resend(log) -> bool:
	"""Also after going live: what was sent to the sandbox was never issued."""
	if log.status in RESENDABLE:
		return True
	return (
		log.status in ("Submitted", "Accepted")
		and log.environment == "Sandbox"
		and frappe.db.get_single_value(jobs.SETTINGS, "environment") == "Production"
	)


def _invoice(sales_invoice: str, ptype: str = "read"):
	doc = frappe.get_doc("Sales Invoice", sales_invoice)
	doc.check_permission(ptype)
	return doc


@frappe.whitelist()
def get_status(sales_invoice: str) -> dict:
	"""Everything the Sales Invoice form shows about the e-invoice."""
	si = _invoice(sales_invoice)
	info = {
		"status": si.get("uae_einvoice_status"),
		"type_code": si.get("uae_invoice_type_code"),
		"type_reason": si.get("uae_invoice_type_reason"),
		"uuid": si.get("uae_einvoice_uuid"),
		"log": si.get("uae_einvoice_log"),
		"can_resend": False,
		"can_send": False,
	}
	is_manager = bool(set(MANAGER_ROLES) & set(frappe.get_roles()))
	if si.uae_einvoice_log:
		log = frappe.db.get_value(
			LOG,
			si.uae_einvoice_log,
			[
				"status",
				"environment",
				"error_message",
				"asp_status_message",
				"asp_reference",
				"retry_count",
				"next_retry_at",
				"xml_file",
				"validation_passed",
			],
			as_dict=True,
		)
		info.update(log=si.uae_einvoice_log, **log)
		info["has_xml"] = bool(log.xml_file)
		info["can_resend"] = is_manager and si.docstatus == 1 and can_resend(log) and jobs.is_applicable(si)
	elif si.docstatus == 1 and si.get("uae_einvoice_status") != "Not Applicable":
		# Submitted before e-invoicing was enabled, or queueing failed.
		info["can_send"] = is_manager and jobs.is_applicable(si)
	return info


@frappe.whitelist(methods=["POST"])
def check_before_submit(sales_invoice: str) -> list[str]:
	"""What would make this draft fail as an e-invoice. After submitting, most fields are
	locked, so the form asks this first. Saves and sends nothing."""
	from uae_einvoice.einvoice.mapping import NotApplicable
	from uae_einvoice.einvoice.readiness import invoice_problems

	si = _invoice(sales_invoice)
	if si.docstatus != 0 or not jobs.is_applicable(si):
		return []
	try:
		return invoice_problems(si, frappe.get_cached_doc(jobs.SETTINGS))
	except NotApplicable:
		return []


@frappe.whitelist(methods=["POST"])
def resend(sales_invoice: str) -> str:
	"""Queue a failed or rejected e-invoice again (or send one that was never queued).
	The UUID is kept (decision Q-2), so the ASP can recognise the resubmission."""
	require_manager()
	si = _invoice(sales_invoice)
	if si.docstatus != 1:
		frappe.throw(_("Only submitted invoices can be sent."))
	if not jobs.is_applicable(si):
		frappe.throw(_("E-invoicing does not apply to this invoice (check Settings and the customer)."))
	if si.uae_einvoice_log:
		# Locked, so that a second click or a running job is seen here.
		log = frappe.get_doc(LOG, si.uae_einvoice_log, for_update=True)
		if not can_resend(log):
			frappe.throw(
				_("This e-invoice is {0}; only failed or rejected e-invoices can be resent.").format(
					_(log.status)
				)
			)
		settings = frappe.get_cached_doc(jobs.SETTINGS)
		log.set_status(
			"Queued",
			retry_count=0,
			next_retry_at=None,
			error_message=None,
			environment=settings.environment,
			asp_adapter=settings.asp_adapter,
			# What the sandbox delivered was never issued.
			delivered=log.delivered if log.environment == settings.environment else 0,
		)
		log.add_comment("Info", _("Resent by {0}").format(frappe.session.user))
		jobs.enqueue(log.name)
		return log.name
	log_name = jobs.queue_invoice(si)
	if not log_name:
		frappe.throw(_("E-invoicing does not apply to this invoice (check Settings and the customer)."))
	return log_name


@frappe.whitelist()
def get_xml(sales_invoice: str | None = None, log: str | None = None) -> dict:
	"""The generated XML and validation report, for the View XML dialog."""
	if log:
		log_doc = frappe.get_doc(LOG, log)
		log_doc.check_permission("read")
	else:
		si = _invoice(sales_invoice)
		if not si.uae_einvoice_log:
			frappe.throw(_("No e-invoice has been generated for this invoice yet."))
		log_doc = frappe.get_doc(LOG, si.uae_einvoice_log)
	if not log_doc.xml_file:
		frappe.throw(_("No XML has been generated yet."))
	file = frappe.get_doc("File", {"file_url": log_doc.xml_file, "attached_to_name": log_doc.name})
	report = json.loads(log_doc.validation_report or "{}")
	content = file.get_content()
	return {
		"xml": content.decode("utf-8") if isinstance(content, bytes) else content,
		"file_url": log_doc.xml_file,
		"file_name": file.file_name,
		"validation": report,
		"log": log_doc.name,
	}


@frappe.whitelist(methods=["POST"])
def reprocess_inbound(log: str) -> str:
	"""Match a received e-invoice again, after fixing a supplier, item or setting."""
	from uae_einvoice.einvoice import inbound

	require_manager()
	log_doc = frappe.get_doc(LOG, log)
	if log_doc.direction != "Inbound":
		frappe.throw(_("Only received e-invoices can be reprocessed."))
	if log_doc.reference_doctype == "Purchase Invoice" and log_doc.reference_name:
		frappe.throw(
			_("Draft {0} already exists for this e-invoice. Delete it first to create a new one.").format(
				log_doc.reference_name
			)
		)
	inbound.process_inbound(log)
	return frappe.db.get_value(LOG, log, "status")
