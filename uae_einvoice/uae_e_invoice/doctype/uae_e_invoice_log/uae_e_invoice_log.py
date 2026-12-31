import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import now_datetime

TERMINAL_STATUSES = ("Accepted", "Rejected", "Failed", "Cancelled", "Draft Created")

# Timestamp field set when the log enters each status.
STATUS_TIMESTAMP = {
	"Queued": "queued_at",
	"Validated": "validated_at",
	"Submitted": "submitted_at",
	"Received": "queued_at",
}


class UAEEInvoiceLog(Document):
	def before_insert(self):
		if not self.queued_at:
			self.queued_at = now_datetime()

	def validate(self):
		"""Only the app changes a log (with db_set). An edited status, also one set through the
		API, would lift the block on cancelling an invoice that was issued."""
		before = self.get_doc_before_save()
		if before and any(
			str(self.get(df.fieldname) or "") != str(before.get(df.fieldname) or "")
			for df in self.meta.fields
			if df.fieldtype not in frappe.model.no_value_fields
		):
			frappe.throw(_("An e-invoice log is a record of what happened and cannot be edited."))

	def set_status(self, status: str, message: str | None = None, **values):
		"""Move to a new status and stamp its timestamp. Saves with db_set so it works on
		a log created by a background job, without touching modified-by checks."""
		now = now_datetime()
		updates = {"status": status, "last_status_at": now, **values}
		if status in STATUS_TIMESTAMP:
			updates[STATUS_TIMESTAMP[status]] = now
		if status in TERMINAL_STATUSES:
			updates["completed_at"] = now
		if message is not None:
			field = "error_message" if status in ("Rejected", "Failed") else "asp_status_message"
			updates[field] = message
		self.db_set(updates, commit=False)

		if self.direction == "Outbound" and self.reference_doctype == "Sales Invoice" and self.reference_name:
			frappe.db.set_value(
				"Sales Invoice", self.reference_name, "uae_einvoice_status", status, update_modified=False
			)
			# Refresh any open Sales Invoice form once the change is committed.
			frappe.publish_realtime(
				"uae_einvoice_status",
				{"sales_invoice": self.reference_name, "status": status},
				doctype="Sales Invoice",
				docname=self.reference_name,
				after_commit=True,
			)
