"""Inbound flow: e-invoices received through the ASP -> draft Purchase Invoices.

Receiving is mandatory for every business, so every document is stored, whatever its
state. Rules (from the brief):

- A Purchase Invoice is only ever created as a draft; nothing here submits.
- Nothing is guessed silently: every supplier, item, unit, tax or total that cannot be
  matched is written to the log's Review Notes and to the draft itself.
- A supplier is never created automatically. Without a matched company and supplier no
  draft is made; the log is Needs Review and can be reprocessed after the fix.

Status flow (inbound): Received, then Draft Created (everything matched), Needs Review, or
Own Copy (this site sent it, to a company it does not handle).
Failed is used when the document cannot be read at all.
"""

from __future__ import annotations

import hashlib
import json

import frappe
from frappe import _
from frappe.utils import flt, nowdate, strip_html_tags
from frappe.utils.synchronization import LockTimeoutError, filelock

from uae_einvoice.asp.base import ASPError
from uae_einvoice.asp.registry import get_adapter
from uae_einvoice.einvoice.model import CREDIT_NOTE_TYPES, EInvoice
from uae_einvoice.einvoice.parser import ParseError, parse
from uae_einvoice.einvoice.validation import validate
from uae_einvoice.validators import tin_from_trn

SETTINGS = "UAE E-Invoice Settings"
LOG = "UAE E-Invoice Log"
TOTAL_TOLERANCE = 0.01


# Pull -------------------------------------------------------------------------------


def pull_inbound():
	"""Fetch new documents, store each one, then acknowledge it. Run by the scheduler and by
	webhooks; the lock keeps two runs from storing the same document twice."""
	try:
		with filelock("uae_einvoice_pull_inbound", timeout=1):
			_pull_inbound()
	except LockTimeoutError:
		return  # another run is busy; anything it misses comes with the next one


def _pull_inbound():
	settings = frappe.get_cached_doc(SETTINGS)
	if not settings.enabled or not settings.pull_inbound:
		return
	adapter = get_adapter(settings)
	documents = []
	try:
		adapter.authenticate()
		documents = adapter.fetch_inbound()
	except ASPError:
		frappe.log_error(title="UAE e-invoice: could not fetch inbound documents")

	for document in documents:
		try:
			log_name = receive(document.reference, document.xml, settings)
			# Stored for good before the ASP is told it can forget the document.
			frappe.db.commit()  # nosemgrep
		except Exception:
			frappe.db.rollback()
			frappe.log_error(title=f"UAE e-invoice: could not store inbound {document.reference}")
			continue
		try:
			adapter.acknowledge(document.reference)
		except ASPError:
			# Not fatal: the next fetch returns it again and receive() recognises it.
			frappe.log_error(title=f"UAE e-invoice: could not acknowledge {document.reference}")
		_process_stored(log_name)

	# Stored earlier, but the worker stopped before processing: the ASP does not send these again.
	for log_name in frappe.get_all(
		LOG, filters={"direction": "Inbound", "status": "Received"}, pluck="name", order_by="creation asc"
	):
		_process_stored(log_name)


def _process_stored(log_name: str):
	try:
		process_inbound(log_name)
		frappe.db.commit()  # nosemgrep
	except Exception as e:
		frappe.db.rollback()
		needs_review(log_name, e)
		frappe.db.commit()  # nosemgrep


def needs_review(log_name: str, exception: Exception):
	"""ERPNext refused the draft (a closed period, a missing account) or something unexpected
	happened. Say so on the log: left at Received, it could not even be reprocessed."""
	error = frappe.log_error(title=f"UAE e-invoice: could not process inbound log {log_name}")
	reason = strip_html_tags(str(exception)).strip() or type(exception).__name__
	frappe.get_doc(LOG, log_name).set_status(
		"Needs Review",
		review_notes=_("The draft could not be created: {0}. Details: Error Log {1}").format(
			reason, error.name if error else "-"
		),
	)


def receive(reference: str, xml: bytes, settings=None) -> str:
	"""Store a received document as an Inbound log. Idempotent on the ASP reference."""
	settings = settings or frappe.get_cached_doc(SETTINGS)
	existing = frappe.db.get_value(LOG, {"direction": "Inbound", "asp_reference": reference})
	if existing:
		return existing
	log = frappe.get_doc(
		{
			"doctype": LOG,
			"direction": "Inbound",
			"status": "Received",
			"asp_reference": reference,
			"asp_adapter": settings.asp_adapter,
			"environment": settings.environment,
			"xml_sha256": hashlib.sha256(xml).hexdigest(),
		}
	).insert(ignore_permissions=True)
	file = frappe.get_doc(
		{
			"doctype": "File",
			"file_name": f"inbound-{log.name}.xml",
			"content": xml,
			"is_private": 1,
			"attached_to_doctype": LOG,
			"attached_to_name": log.name,
			"attached_to_field": "xml_file",
		}
	).insert(ignore_permissions=True)
	log.db_set("xml_file", file.file_url)
	return log.name


# Process ----------------------------------------------------------------------------


def process_inbound(log_name: str):
	"""Parse, validate, match and create the draft Purchase Invoice. Safe to rerun
	(Reprocess) until a draft exists."""
	# Locked, so that Reprocess clicked twice, or during a pull, cannot create two drafts.
	log = frappe.get_doc(LOG, log_name, for_update=True)
	if log.reference_doctype == "Purchase Invoice" and log.reference_name:
		return  # already has its draft
	xml = _read_xml(log)
	try:
		inv = parse(xml)
	except ParseError as e:
		log.set_status("Failed", str(e))
		return

	report = validate(xml)
	log.db_set(
		{
			"document_type_code": short(inv.type_code),
			"document_number": short(inv.number),
			"uuid": short(inv.uuid),
			"counterparty_endpoint": short(f"{inv.seller.endpoint_scheme}:{inv.seller.endpoint_id}"),
			"validation_passed": int(report.passed),
			"validation_report": json.dumps(report.as_dict(), indent=1),
		}
	)

	matcher = Matcher(inv, frappe.get_cached_doc(SETTINGS))
	if not report.passed:
		matcher.flag(
			_("The received XML fails PINT AE validation: {0}").format(
				", ".join(sorted({f.rule_id for f in report.errors}))
			)
		)
	pi = matcher.build_purchase_invoice()
	if matcher.company:
		log.db_set("company", matcher.company)
	# The notes quote the received document, which anybody can fill with markup.
	notes = "\n".join(f"- {strip_html_tags(n)}" for n in matcher.notes)

	if pi is None and not matcher.company and _sent_by_this_site(inv.uuid):
		# One ASP login can own several companies, so what one sends to another comes back.
		log.set_status("Own Copy", review_notes=None)
		return
	if pi is None:
		log.set_status("Needs Review", review_notes=notes)
		return
	pi.uae_einvoice_log = log.name
	pi.uae_einvoice_review = notes or None
	pi.flags.ignore_permissions = True
	pi.insert()  # draft only; never submitted here
	if matcher.rounding:
		pi.add_comment(
			"Comment",
			_(
				"The supplier's prices have more decimals than ERPNext keeps. The Additional Discount includes "
				"{0} for this, so that the total equals the e-invoice."
			).format(matcher.rounding),
		)
	if notes:
		pi.add_comment(
			"Comment", _("Created from e-invoice {0}. Please review:").format(log.name) + "\n" + notes
		)
	log.db_set({"reference_doctype": "Purchase Invoice", "reference_name": pi.name})
	log.set_status("Needs Review" if notes else "Draft Created", review_notes=notes or None)


def release_draft(doc, method=None):
	"""Purchase Invoice on_trash. The log's link would block deleting the draft, which is how
	a user starts over; the received document stays and can be reprocessed."""
	for name in frappe.get_all(
		LOG,
		filters={
			"direction": "Inbound",
			"reference_doctype": "Purchase Invoice",
			"reference_name": doc.name,
		},
		pluck="name",
	):
		frappe.get_doc(LOG, name).set_status(
			"Needs Review",
			reference_doctype=None,
			reference_name=None,
			review_notes=_("Purchase Invoice {0} was deleted. Click Reprocess to create a new draft.").format(
				doc.name
			),
		)


def short(value: str) -> str:
	"""Received text for a Data field of the log, which holds 140 characters."""
	return strip_html_tags(value or "")[:140]


def _sent_by_this_site(document_uuid: str | None) -> bool:
	return bool(document_uuid) and bool(
		frappe.db.exists(LOG, {"direction": "Outbound", "uuid": document_uuid})
	)


def _read_xml(log) -> bytes:
	file = frappe.get_doc("File", {"file_url": log.xml_file, "attached_to_name": log.name})
	content = file.get_content()
	return content if isinstance(content, bytes) else content.encode("utf-8")


# Matching ---------------------------------------------------------------------------


class Matcher:
	def __init__(self, inv: EInvoice, settings):
		self.inv = inv
		self.settings = settings
		self.notes: list[str] = []
		self.rounding = 0.0  # see absorb_price_rounding
		self.company: str | None = None
		self.supplier: str | None = None

	def flag(self, note: str):
		self.notes.append(note)

	def build_purchase_invoice(self):
		inv = self.inv
		self.company = self.match_company()
		self.supplier = self.match_supplier()
		if not (self.company and self.supplier):
			return None

		existing = frappe.db.get_value(
			"Purchase Invoice",
			{"supplier": self.supplier, "bill_no": inv.number, "docstatus": ["<", 2]},
		)
		if existing:
			self.flag(
				_("Purchase Invoice {0} already has supplier invoice number {1}.").format(
					existing, inv.number
				)
			)
			return None

		is_return = inv.type_code in CREDIT_NOTE_TYPES
		sign = -1 if is_return else 1
		company_row = self.settings.get_company_row(self.company)
		pi = frappe.get_doc(
			{
				"doctype": "Purchase Invoice",
				"company": self.company,
				"supplier": self.supplier,
				"bill_no": inv.number,
				"bill_date": inv.issue_date,
				"posting_date": nowdate(),
				"due_date": inv.due_date if inv.due_date and not is_return else None,
				"currency": inv.currency,
				"conversion_rate": flt(inv.exchange_rate) if inv.exchange_rate else 1,
				"is_return": int(is_return),
				"taxes_and_charges": company_row.purchase_taxes_template if company_row else None,
				"items": [],
			}
		)
		if inv.currency != "AED" and not inv.exchange_rate:
			self.flag(_("No exchange rate in the document; check the conversion rate."))
		if is_return:
			self.match_return_against(pi)
		if not pi.taxes_and_charges:
			self.flag(
				_("No Purchase Taxes Template is set for {0} in {1}; taxes were not added.").format(
					self.company, SETTINGS
				)
			)

		for line in inv.lines:
			row = self.line_row(line, sign)
			if row is None:
				return None
			pi.append("items", row)

		for ac in inv.allowances_charges:
			if not ac.is_charge:
				pi.discount_amount = flt(pi.discount_amount) + sign * flt(ac.amount)
				pi.apply_discount_on = "Net Total"
			else:
				self.flag(
					_(
						"Document-level charge {0} ({1}) was not added; add it to the taxes and charges."
					).format(ac.amount, ac.reason or ac.reason_code or "")
				)
		if any(line.category.code == "AE" for line in inv.lines):
			self.flag(_("Reverse charge supply: account for the VAT yourself (the supplier charged none)."))

		matched_templates = [row.item_tax_template for row in pi.items]
		pi.set_missing_values()
		if inv.due_date and not is_return:
			# The supplier's own payment terms would replace the due date on the e-invoice,
			# again each time the draft is saved.
			pi.ignore_default_payment_terms_template = 1
			pi.payment_terms_template = None
			pi.payment_schedule = []
			pi.due_date = inv.due_date
		if pi.taxes_and_charges:
			pi.set_taxes()
		pi.calculate_taxes_and_totals()
		self.absorb_price_rounding(pi, sign)
		# ERPNext only allows an item the tax templates listed on the item or its group
		# (validate_item_tax_template) and silently swaps any other for the first allowed one.
		for row, template, line in zip(pi.items, matched_templates, inv.lines, strict=True):
			if template and row.item_tax_template != template:
				self.flag(
					_(
						"Line {0} ({1}): the e-invoice is VAT category {2} ({3}), but item {4} only allows "
						"template {5}, so the draft uses that. Add {3} to the item's taxes or correct the draft."
					).format(
						line.id, line.name, line.category.code, template, row.item_code, row.item_tax_template
					)
				)
		self.compare_totals(pi)
		return pi

	# Parties ---------------------------------------------------------------------

	def match_company(self) -> str | None:
		buyer = self.inv.buyer
		for row in self.settings.companies:
			if not row.enabled:
				continue
			company = frappe.get_cached_doc("Company", row.company)
			tin = company.get("uae_tin") or (tin_from_trn(company.tax_id) if company.tax_id else None)
			if buyer.endpoint_scheme == "0235" and buyer.endpoint_id == tin:
				return company.name
			if buyer.vat_id and buyer.vat_id == company.tax_id:
				self.flag(
					_("Matched {0} by TRN, but the buyer endpoint {1}:{2} is not its own ({3}).").format(
						company.name, buyer.endpoint_scheme, buyer.endpoint_id, tin
					)
				)
				return company.name
		self.flag(
			_("Not addressed to an enabled company: buyer endpoint {0}:{1}, TRN {2}.").format(
				buyer.endpoint_scheme, buyer.endpoint_id, buyer.vat_id or "-"
			)
		)
		return None

	def match_supplier(self) -> str | None:
		seller = self.inv.seller
		candidates = []
		if seller.endpoint_id:
			candidates.append(
				{
					"uae_peppol_endpoint": seller.endpoint_id,
					"uae_peppol_scheme": seller.endpoint_scheme or "0235",
				}
			)
		if seller.vat_id:
			candidates.append({"tax_id": seller.vat_id})
		if seller.tax_registration_id:
			candidates.append({"uae_tin": seller.tax_registration_id})
		for filters in candidates:
			names = frappe.get_all("Supplier", filters={**filters, "disabled": 0}, pluck="name")
			if len(names) == 1:
				return names[0]
			if len(names) > 1:
				self.flag(
					_("Several suppliers match {0}: {1}. Keep only one.").format(filters, ", ".join(names))
				)
				return None
		self.flag(
			_(
				"No supplier matches {0} (endpoint {1}:{2}, TRN {3}). Create the supplier or set its Peppol "
				"Endpoint ID or Tax ID, then click Reprocess."
			).format(seller.name, seller.endpoint_scheme, seller.endpoint_id, seller.vat_id or "-")
		)
		return None

	def match_return_against(self, pi):
		for preceding in self.inv.preceding_invoices:
			original = frappe.db.get_value(
				"Purchase Invoice",
				{"supplier": self.supplier, "bill_no": preceding.id, "docstatus": 1, "is_return": 0},
			)
			if original:
				pi.return_against = original
				return
		refs = ", ".join(p.id for p in self.inv.preceding_invoices) or _("none given")
		self.flag(
			_("Credit note: no submitted Purchase Invoice found for the original invoice ({0}).").format(refs)
		)

	# Lines -----------------------------------------------------------------------

	def line_row(self, line, sign: int) -> dict | None:
		item_code, how = self.match_item(line)
		if not item_code:
			fallback = self.settings.inbound_fallback_item
			if not fallback:
				self.flag(
					_(
						"Line {0} ({1}): no matching item and no Fallback Item in Settings; no draft was created."
					).format(line.id, line.name)
				)
				return None
			item_code, how = fallback, "fallback"
			self.flag(
				_("Line {0} ({1}): no matching item, used fallback item {2}. Check the item.").format(
					line.id, line.name, fallback
				)
			)

		uom = self.match_uom(line, item_code)
		rate = flt(line.net_price) / flt(line.base_quantity or 1)
		if line.quantity and abs(flt(line.quantity) * rate - flt(line.net_amount)) > TOTAL_TOLERANCE:
			rate = flt(line.net_amount) / flt(line.quantity)  # the line has its own discount or charge
		row = {
			"item_code": item_code,
			"item_name": (line.name or "")[:140] or None,  # the longest ERPNext takes
			"description": line.description or line.name,
			"qty": flt(line.quantity) * sign,
			"rate": rate,
			"uom": uom,
			"item_tax_template": self.match_tax_template(line, item_code),
		}
		if how == "fallback":
			row["item_name"] = row["item_name"] or item_code
		return {k: v for k, v in row.items() if v is not None}

	def match_item(self, line) -> tuple[str | None, str]:
		if line.seller_item_id:
			item = frappe.db.get_value(
				"Item Supplier",
				{"supplier": self.supplier, "supplier_part_no": line.seller_item_id},
				"parent",
			)
			if item:
				return item, "supplier part number"
		if line.gtin:
			item = frappe.db.get_value("Item Barcode", {"barcode": line.gtin}, "parent")
			if item:
				return item, "GTIN"
		return None, ""

	def match_uom(self, line, item_code: str) -> str | None:
		if line.unit_code:
			uoms = frappe.get_all("UOM", filters={"uae_unece_code": line.unit_code}, pluck="name")
			if len(uoms) == 1:
				return uoms[0]
			# Several units can share a code (Nos, Pcs): the item's own unit settles it.
			own = frappe.get_cached_value("Item", item_code, ["purchase_uom", "stock_uom"])
			for uom in own:
				if uom in uoms:
					return uom
		self.flag(
			_("Line {0} ({1}): unit code {2} has no matching UOM; the item's default unit was used.").format(
				line.id, line.name, line.unit_code or "-"
			)
		)
		return None

	def match_tax_template(self, line, item_code: str) -> str | None:
		category = line.category
		templates = frappe.get_all(
			"Item Tax Template",
			filters={"company": self.company, "uae_vat_category": category.code, "disabled": 0},
			pluck="name",
		)
		# Those the item lists first: ERPNext allows no others on it.
		item_group = frappe.get_cached_value("Item", item_code, "item_group")
		allowed = frappe.get_all(
			"Item Tax", filters={"parent": ["in", [item_code, item_group]]}, pluck="item_tax_template"
		)
		templates.sort(key=lambda name: name not in allowed)
		for name in templates:
			rates = {
				flt(r.tax_rate)
				for r in frappe.get_all(
					"Item Tax Template Detail", filters={"parent": name}, fields=["tax_rate"]
				)
			}
			# AE lines carry the standard rate in the XML but no VAT; the template is 0%.
			expected = 0 if category.code in ("Z", "E", "O", "AE") else flt(category.percent)
			if not rates or expected in rates:
				return name
		self.flag(
			_("Line {0} ({1}): no Item Tax Template for VAT category {2} at {3}%.").format(
				line.id,
				line.name,
				category.code or "-",
				category.percent if category.percent is not None else "-",
			)
		)
		return None

	# Totals ----------------------------------------------------------------------

	def absorb_price_rounding(self, pi, sign: int):
		"""ERPNext rounds a price (usually to 2 decimals), the supplier need not: 1,000 x 0.4567
		becomes 460.00. The VAT return and the payment need the supplier's own total, so the
		difference goes into the discount on the total. Anything larger than rounding can
		explain is left for compare_totals to report."""
		totals = self.inv.totals
		expected = sign * (flt(totals.tax_exclusive) - flt(totals.charge_total))  # charges are not added
		difference = flt(pi.net_total - expected, 2)
		half_step = 0.5 / 10 ** pi.items[0].precision("rate")
		explained = sum(abs(row.qty) * half_step + 0.005 for row in pi.items)
		if not difference or abs(difference) > explained:
			return
		pi.apply_discount_on = "Net Total"
		pi.discount_amount = flt(pi.discount_amount) + difference
		pi.calculate_taxes_and_totals()
		self.rounding = difference

	def compare_totals(self, pi):
		sign = -1 if pi.is_return else 1
		expected = flt(self.inv.totals.tax_inclusive) * sign
		if flt(abs(flt(pi.grand_total) - expected), 2) > TOTAL_TOLERANCE:
			self.flag(
				_("Total with VAT differs: draft {0}, e-invoice {1}. Check taxes and prices.").format(
					flt(pi.grand_total), expected
				)
			)
		expected_tax = flt(self.inv.tax_amount) * sign
		if flt(abs(flt(pi.total_taxes_and_charges) - expected_tax), 2) > TOTAL_TOLERANCE:
			self.flag(
				_("VAT differs: draft {0}, e-invoice {1}.").format(
					flt(pi.total_taxes_and_charges), expected_tax
				)
			)
