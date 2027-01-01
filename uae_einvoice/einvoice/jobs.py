"""Outbound flow: queue on submit, then generate, validate and send in the background.

Status flow on the UAE E-Invoice Log:

- Queued, then Validated, then Submitted, then Accepted or Rejected.
- Failed: a data error, a permanent ASP error, or retries exhausted.
- Cancelled: the Sales Invoice was cancelled before it was issued.

Invoice submission never waits on, or fails because of, any of this: on_submit only
writes the log and enqueues a job that runs after the commit.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import timedelta

import frappe
from frappe import _
from frappe.utils import add_to_date, now_datetime

from uae_einvoice.asp.base import ASPError, ASPStatus, ASPTransientError
from uae_einvoice.asp.registry import get_adapter
from uae_einvoice.einvoice.mapping import MappingError, NotApplicable, build
from uae_einvoice.einvoice.serializer import to_xml
from uae_einvoice.einvoice.validation import validate

SETTINGS = "UAE E-Invoice Settings"
LOG = "UAE E-Invoice Log"
# A Queued log without a retry time whose job has not started within this time is
# re-enqueued (the worker may have restarted and lost it).
STALE_QUEUED_AFTER = timedelta(minutes=15)
POLL_BATCH = 200
# Set by the app on the Sales Invoice; they describe one document and never its amendment.
OUTCOME_FIELDS = (
	"uae_einvoice_status",
	"uae_einvoice_log",
	"uae_einvoice_uuid",
	"uae_invoice_type_code",
	"uae_invoice_type_reason",
)


# Queueing ---------------------------------------------------------------------------


def on_submit(doc, method=None):
	"""Sales Invoice on_submit. Must never raise."""
	try:
		queue_invoice(doc)
	except Exception:
		frappe.log_error(title=f"UAE e-invoice: could not queue {doc.name}")


def is_applicable(doc, settings=None) -> bool:
	settings = settings or frappe.get_cached_doc(SETTINGS)
	if not settings.enabled or not settings.get_company_row(doc.company):
		return False
	if doc.get("is_opening") == "Yes":
		return False  # a balance brought forward, invoiced in the previous system
	return not frappe.get_cached_value("Customer", doc.customer, "uae_einvoice_not_applicable")


def queue_invoice(doc) -> str | None:
	"""Create (or reuse) the outbound log and enqueue processing. Returns the log name."""
	settings = frappe.get_cached_doc(SETTINGS)
	if not settings.enabled or not settings.get_company_row(doc.company):
		return None
	if not is_applicable(doc, settings):
		doc.db_set("uae_einvoice_status", "Not Applicable", update_modified=False)
		return None

	# Q-2: generated once, when first queued, and reused on every retry and resend.
	if not doc.get("uae_einvoice_uuid") or _uuid_taken(doc):
		doc.db_set("uae_einvoice_uuid", str(uuid.uuid4()), update_modified=False)

	log_name = frappe.db.get_value(
		LOG, {"direction": "Outbound", "reference_doctype": doc.doctype, "reference_name": doc.name}
	)
	if log_name:
		log = frappe.get_doc(LOG, log_name)
	else:
		log = frappe.get_doc(
			{
				"doctype": LOG,
				"direction": "Outbound",
				"reference_doctype": doc.doctype,
				"reference_name": doc.name,
				"company": doc.company,
				"uuid": doc.uae_einvoice_uuid,
				"asp_adapter": settings.asp_adapter,
				"environment": settings.environment,
			}
		).insert(ignore_permissions=True)
	log.set_status("Queued", next_retry_at=None)
	doc.db_set("uae_einvoice_log", log.name, update_modified=False)
	enqueue(log.name)
	return log.name


def _uuid_taken(doc) -> bool:
	"""Whether the UUID belongs to another document, for example the one this one amends."""
	return bool(
		frappe.db.exists(
			LOG, {"direction": "Outbound", "uuid": doc.uae_einvoice_uuid, "reference_name": ["!=", doc.name]}
		)
	)


def reset_amended(doc, method=None):
	"""Sales Invoice before_insert. Amending copies every field, also the no_copy ones, but the
	amended invoice is a new document: it needs its own UUID, log and status. So does a copy
	made by a script with frappe.copy_doc, which keeps them as well."""
	if doc.get("amended_from") or doc.get("uae_einvoice_log"):
		for field in OUTCOME_FIELDS:
			doc.set(field, None)


def before_cancel(doc, method=None):
	"""Sales Invoice before_cancel. An issued e-invoice is with the buyer and the FTA, so only
	a credit note can reverse it. One that was not issued yet must not go out any more."""
	# Same order as _process_log, so a running job finishes first and cannot deadlock with this.
	frappe.db.get_value(doc.doctype, doc.name, "name", for_update=True)
	log = frappe.db.get_value(
		LOG,
		{"direction": "Outbound", "reference_doctype": doc.doctype, "reference_name": doc.name},
		["name", "status", "environment", "delivered"],
		as_dict=True,
		for_update=True,
	)
	if not log:
		return
	issued = log.status in ("Submitted", "Accepted") or log.delivered
	if issued and log.environment == "Production":
		frappe.throw(
			_(
				"This invoice was already issued as a UAE e-invoice, so it cannot be cancelled. "
				"Create a credit note (Create > Return / Credit Note) instead."
			),
			title=_("E-invoice already issued"),
		)
	log = frappe.get_doc(LOG, log.name)
	if log.environment == "Production" and log.status in ("Queued", "Failed"):
		check_not_sent(log, doc.name)
	log.set_status("Cancelled", next_retry_at=None)
	doc.uae_einvoice_status = "Cancelled"  # cancelling saves the whole document after this


def check_not_sent(log, document_number: str):
	"""A timeout does not tell whether the ASP stored the document. Ask before cancelling."""
	settings = frappe.get_cached_doc(SETTINGS)
	xml = _stored_xml(log) if log.validation_passed else None
	if not xml or (settings.asp_adapter, settings.environment) != (log.asp_adapter, log.environment):
		return  # it never got as far as sending, or the ASP that would know is no longer set up
	try:
		adapter = get_adapter(settings)
		adapter.authenticate()
		reference = adapter.find_sent(xml, uuid=log.uuid, document_number=document_number)
	except ASPError as e:
		frappe.throw(
			_(
				"An attempt was made to send this e-invoice, and it could not be checked whether your ASP "
				"has it: {0}. Try to cancel again later."
			).format(frappe.utils.escape_html(str(e))),
			title=_("E-invoice may have been issued"),
		)
	if reference:
		frappe.throw(
			_(
				"Your ASP already has this e-invoice, although its answer did not arrive, so it cannot be "
				"cancelled. Its status is updated at the next attempt or when you click Resend. Then "
				"create a credit note (Create > Return / Credit Note)."
			),
			title=_("E-invoice already issued"),
		)


def _stored_xml(log) -> bytes | None:
	name = log.xml_file and frappe.db.get_value(
		"File", {"file_url": log.xml_file, "attached_to_doctype": LOG, "attached_to_name": log.name}
	)
	if not name:
		return None
	content = frappe.get_doc("File", name).get_content()
	return content.encode("utf-8") if isinstance(content, str) else content


def enqueue(log_name: str):
	frappe.enqueue(
		"uae_einvoice.einvoice.jobs.process_log",
		queue="short",
		log_name=log_name,
		job_id=f"uae_einvoice::{log_name}",
		deduplicate=True,
		enqueue_after_commit=True,
	)


# Processing -------------------------------------------------------------------------


def process_log(log_name: str):
	"""Generate, validate and send one outbound document. Safe to run more than once."""
	savepoint = "uae_einvoice_process_log"
	frappe.db.savepoint(savepoint)
	try:
		_process_log(log_name)
	except (frappe.QueryDeadlockError, frappe.QueryTimeoutError):
		# Another job or user is working on this invoice, and the database has already undone
		# this transaction. If the log is still Queued, the stale-job sweep picks it up.
		frappe.db.rollback()
	except Exception:
		# A bug, not a data or ASP problem. Undo this job's partial writes only, then fail
		# the log so the stale-job sweep does not retry it forever. Traceback: Error Log.
		frappe.db.rollback(save_point=savepoint)
		error = frappe.log_error(title=f"UAE e-invoice: unexpected error processing {log_name}")
		frappe.get_doc(LOG, log_name).set_status(
			"Failed", _("Unexpected error, see Error Log {0}").format(error.name), next_retry_at=None
		)


def _process_log(log_name: str):
	# Row locks: a duplicate job for the same log waits here, then sees the new status. The
	# invoice comes first, as in before_cancel.
	reference = frappe.db.get_value(LOG, log_name, ["reference_doctype", "reference_name"])
	frappe.db.get_value(*reference, "name", for_update=True)
	status = frappe.db.get_value(LOG, log_name, "status", for_update=True)
	if status != "Queued":
		return
	log = frappe.get_doc(LOG, log_name)
	settings = frappe.get_cached_doc(SETTINGS)
	if not settings.enabled:
		return  # still Queued: it goes out if e-invoicing is switched on again
	if log.environment != settings.environment:
		# Never let a test document out for real because it was still waiting for a retry.
		log.set_status(
			"Failed",
			_("This e-invoice was queued for {0}, but Settings now say {1}. Use Resend to send it.").format(
				log.environment, settings.environment
			),
			next_retry_at=None,
		)
		return
	si = frappe.get_doc(log.reference_doctype, log.reference_name)

	try:
		xml = generate(si, log, settings)
	except NotApplicable as e:
		log.set_status("Failed", str(e))
		return
	except (MappingError, frappe.ValidationError) as e:
		log.set_status("Failed", _strip_html(str(e)))
		return
	if xml is None:
		return  # validation failed; status already set

	try:
		adapter = get_adapter(settings)
		adapter.authenticate()
		result = adapter.submit(xml, uuid=log.uuid, document_number=si.name)
	except ASPTransientError as e:
		schedule_retry(log, settings, str(e))
		return
	except ASPError as e:
		log.set_status("Failed", f"{type(e).__name__}: {e}", next_retry_at=None)
		return

	log.set_status(
		"Submitted",
		# The ASP in Settings may have changed while this waited; polling goes by this name.
		asp_adapter=settings.asp_adapter,
		asp_reference=result.reference,
		asp_status_message=_("Waiting for the ASP's confirmation"),
		error_message=None,
		next_retry_at=None,
	)


def generate(si, log, settings) -> bytes | None:
	"""Map, serialize and validate; store the XML and the report on the log."""
	inv = build(si, settings)
	si.db_set(
		{"uae_invoice_type_code": inv.type_code, "uae_invoice_type_reason": inv.type_reason},
		update_modified=False,
	)
	xml = to_xml(inv)
	report = validate(xml)
	attach_xml(log, si, xml)
	log.db_set(
		{
			"document_type_code": inv.type_code,
			"counterparty_endpoint": f"{inv.buyer.endpoint_scheme}:{inv.buyer.endpoint_id}",
			"xml_sha256": hashlib.sha256(xml).hexdigest(),
			"validation_passed": int(report.passed),
			"validation_report": json.dumps(report.as_dict(), indent=1),
		}
	)
	if not report.passed:
		rules = ", ".join(sorted({f.rule_id for f in report.errors}))
		log.set_status("Failed", _("The generated XML failed validation: {0}").format(rules))
		return None
	log.set_status("Validated")
	return xml


def attach_xml(log, si, xml: bytes):
	"""Keep exactly one private XML file on the log: the latest one generated."""
	for old in frappe.get_all(
		"File", filters={"attached_to_doctype": LOG, "attached_to_name": log.name}, pluck="name"
	):
		frappe.delete_doc("File", old, ignore_permissions=True, force=True)
	file = frappe.get_doc(
		{
			"doctype": "File",
			"file_name": f"{si.name}.xml",
			"content": xml,
			"is_private": 1,
			"attached_to_doctype": LOG,
			"attached_to_name": log.name,
			"attached_to_field": "xml_file",
		}
	).insert(ignore_permissions=True)
	log.db_set("xml_file", file.file_url)


# Retries ----------------------------------------------------------------------------


def backoff_minutes(retry_count: int, settings) -> float:
	"""Delay before retry number retry_count (1-based)."""
	initial = float(settings.retry_initial_delay_minutes or 5)
	factor = float(settings.retry_backoff_factor or 2)
	ceiling = float(settings.retry_max_delay_minutes or 360)
	return min(initial * factor ** (retry_count - 1), ceiling)


def schedule_retry(log, settings, message: str):
	retry_count = (log.retry_count or 0) + 1
	if retry_count > int(settings.max_retries or 0):
		log.set_status(
			"Failed",
			_("Gave up after {0} attempts. Last error: {1}").format(retry_count, message),
			retry_count=retry_count,
			next_retry_at=None,
		)
		return
	delay = backoff_minutes(retry_count, settings)
	log.set_status(
		"Queued",
		retry_count=retry_count,
		next_retry_at=add_to_date(now_datetime(), minutes=delay),
		error_message=_("Attempt {0} failed, retrying in {1} min: {2}").format(retry_count, delay, message),
	)


# Scheduler --------------------------------------------------------------------------


def retry_due():
	"""Enqueue logs whose retry time has come, and Queued logs whose job was lost."""
	if not frappe.db.get_single_value(SETTINGS, "enabled"):
		return
	now = now_datetime()
	due = frappe.get_all(
		LOG,
		filters={"direction": "Outbound", "status": "Queued", "next_retry_at": ["<=", now]},
		pluck="name",
	)
	stale = frappe.get_all(
		LOG,
		filters={
			"direction": "Outbound",
			"status": "Queued",
			"next_retry_at": ["is", "not set"],
			"modified": ["<", now - STALE_QUEUED_AFTER],
		},
		pluck="name",
	)
	for name in due + stale:
		enqueue(name)


def poll_statuses():
	"""Ask the ASP about every Submitted document."""
	settings = frappe.get_cached_doc(SETTINGS)
	if not settings.enabled:
		return
	names = frappe.get_all(
		LOG,
		# What another environment or provider holds, this one cannot tell anything about.
		filters={
			"direction": "Outbound",
			"status": "Submitted",
			"environment": settings.environment,
			"asp_adapter": settings.asp_adapter,
		},
		pluck="name",
		# Longest unasked first: documents that stay undecided must not keep others out of the batch.
		order_by="last_status_at asc",
		limit=POLL_BATCH,
	)
	if not names:
		return
	adapter = get_adapter(settings)
	try:
		adapter.authenticate()
	except ASPError:
		frappe.log_error(title="UAE e-invoice: status poll could not authenticate")
		return
	for name in names:
		poll_log(adapter, name)


def refresh_status(log_name: str):
	"""Ask the ASP about one document now, for example because its webhook reported a change."""
	settings = frappe.get_cached_doc(SETTINGS)
	if not settings.enabled or frappe.db.get_value(LOG, log_name, "status") != "Submitted":
		return
	adapter = get_adapter(settings)
	try:
		adapter.authenticate()
	except ASPError:
		return  # the scheduled poll tries again, and logs the error
	poll_log(adapter, log_name)


def poll_log(adapter, name: str):
	log = frappe.get_doc(LOG, name)
	try:
		result = adapter.get_status(log.asp_reference)
	except ASPError:
		_asked(name)
		return  # try again on the next poll
	except Exception:
		# One bad log must not stop the others from being polled.
		frappe.log_error(title=f"UAE e-invoice: status poll failed for {name}")
		_asked(name)
		return
	try:
		# The question took a while. Lock in the same order as before_cancel, and drop the
		# answer when the document was cancelled, resent or updated in the meantime.
		frappe.db.get_value(log.reference_doctype, log.reference_name, "name", for_update=True)
		now = frappe.db.get_value(LOG, name, ["status", "asp_reference"], for_update=True)
		if now == ("Submitted", log.asp_reference):
			apply_status(log, result)
		_commit()  # keep no locks during the next lookup: they would block payments
	except (frappe.QueryDeadlockError, frappe.QueryTimeoutError):
		frappe.db.rollback()  # someone is working on this invoice; the next poll tries again


def _asked(name: str):
	"""No answer about this one: let the others go first in the next batch."""
	frappe.db.set_value(LOG, name, "last_status_at", now_datetime(), update_modified=False)
	_commit()


def _commit():
	frappe.db.commit()  # nosemgrep: background job, one document at a time


def apply_status(log, result):
	if result.delivered:
		log.db_set("delivered", 1)
	if result.status == ASPStatus.ACCEPTED:
		log.set_status("Accepted", "; ".join(result.messages) or _("Accepted"))
	elif result.status == ASPStatus.REJECTED:
		log.set_status("Rejected", "; ".join(result.messages) or _("Rejected by the ASP"))
	else:
		# Also clears the note about a problem that has been solved since.
		message = "; ".join(result.messages) or _("Waiting for the ASP's confirmation")
		log.db_set({"last_status_at": now_datetime(), "asp_status_message": message})


# Helpers ----------------------------------------------------------------------------


def _strip_html(text: str) -> str:
	from frappe.utils import strip_html_tags

	# "Heading:<ul><li>a</li><li>b</li></ul>" -> "Heading:\n- a\n- b": one error per line.
	text = text.replace("<ul>", "\n").replace("<li>", "- ").replace("</li>", "\n")
	return "\n".join(line.strip() for line in strip_html_tags(text).splitlines() if line.strip())
