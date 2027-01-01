"""ERPNext Sales Invoice -> EInvoice model.

Implements docs/field_mapping.md. All problems found are collected and raised together
as one MappingError, so the user can fix everything in one pass. Nothing here writes
to the database.
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from html import unescape

import frappe
from frappe import _
from frappe.utils import cstr, flt, getdate, strip_html_tags

from uae_einvoice import codelists
from uae_einvoice.compat import item_wise_tax
from uae_einvoice.einvoice.advances import has_deductions
from uae_einvoice.einvoice.model import (
	MAX_PRICE_PLACES,
	Address,
	AllowanceCharge,
	Contact,
	Delivery,
	EInvoice,
	Line,
	Party,
	PaymentMeans,
	PrecedingInvoice,
	TaxCategory,
	TaxSubtotal,
	Totals,
)
from uae_einvoice.validators import is_valid_tin, is_valid_trn, tin_from_trn

SETTINGS = "UAE E-Invoice Settings"
UAE = "United Arab Emirates"
UAE_STANDARD_RATE = Decimal(5)  # ibr-190-ae; also the Percent of AE lines (see field_mapping.md)
SUBTOTAL_TOLERANCE = Decimal("0.02")  # aligned-ibrp-s-09
CENT = Decimal("0.01")
HALF_CENT = Decimal("0.005")

# Predefined buyer endpoints under scheme 0235 (MoF guidelines 10.2.2 and 10.4).
ENDPOINT_NOT_ONBOARDED = "9900000098"
ENDPOINT_EXPORT = "9900000099"
ENDPOINT_DEEMED_SUPPLY = "9900000097"

# Order of the 8 positions of BTAE-02 (transactiontype code list).
FLAG_FIELDS = (
	"uae_flag_free_zone",
	"uae_flag_deemed_supply",
	"uae_flag_margin_scheme",
	"uae_flag_summary_invoice",
	"uae_flag_continuous_supply",
	"uae_flag_agent_billing",
	"uae_flag_ecommerce",
	"uae_flag_export",
)
TAXABLE_CATEGORIES = ("S", "Z", "AE", "N")
# Categories only a VAT-registered seller can use (ibr-122-ae and ibr-134-ae).
REGISTERED_ONLY_CATEGORIES = {"S": "standard rated", "AE": "reverse charge", "N": "margin scheme"}
# Categories whose lines must carry no VAT on the invoice (the label is used in errors).
ZERO_VAT_CATEGORIES = {"Z": "zero rated", "E": "exempt", "O": "out of scope", "AE": "reverse charge"}
GTIN_BARCODE_TYPES = ("EAN", "EAN-8", "EAN-13", "GTIN", "GTIN-14", "UPC", "UPC-A", "JAN")
DEFAULT_REMARKS = ("No Remarks",)


def is_gtin(code: str | None) -> bool:
	"""8, 12, 13 or 14 digits of which the last is the GS1 check digit."""
	code = (code or "").strip()
	if len(code) not in (8, 12, 13, 14) or not (code.isascii() and code.isdigit()):
		return False
	total = sum(int(digit) * (3 if i % 2 else 1) for i, digit in enumerate(reversed(code)))
	return total % 10 == 0


def find_gtin(barcodes) -> str | None:
	"""Barcode Type is optional in ERPNext, so without one the number itself decides."""
	for row in barcodes or []:
		if row.barcode_type in GTIN_BARCODE_TYPES or (not row.barcode_type and is_gtin(row.barcode)):
			return row.barcode
	return None


class MappingError(frappe.ValidationError):
	pass


class NotApplicable(Exception):
	"""The invoice is outside e-invoicing (company not enabled, consumer customer)."""


def money(value) -> Decimal:
	"""Round to 2 decimals with frappe's flt, so the site's Rounding Method (System
	Settings) applies, exactly as ERPNext rounds its own totals."""
	return Decimal(cstr(flt(value or 0, 2)))


def plain_text(html: str | None) -> str:
	"""Text of a rich-text field: one line per paragraph, "&amp;" as "&"."""
	text = re.sub(r"(?i)<br\s*/?>|</(p|div|li|tr|h[1-6])>", "\n", html or "")
	lines = (" ".join(line.split()) for line in unescape(strip_html_tags(text)).splitlines())
	return "\n".join(line for line in lines if line)


def price_for_amount(price: Decimal, quantity: Decimal, amount: Decimal) -> Decimal:
	"""The unit price that gives the line amount again, as ibr-147-ae calculates it.

	ERPNext's own price usually does. It does not when the prices include VAT (ERPNext rounds
	the price without VAT to 2 decimals) or when quantity x price ends on exactly half a cent
	(the site may round that half down, and the rule calculates in floating point)."""
	difference = quantity * price - amount
	if not quantity or abs(difference) < HALF_CENT - Decimal("0.0000001"):
		return price
	if abs(difference) <= HALF_CENT:
		exact = price - Decimal("0.0001").copy_sign(difference) / quantity
	else:
		exact = amount / quantity
	places = 6 if quantity < 1000 else MAX_PRICE_PLACES
	return exact.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)


def dec(value) -> Decimal:
	return Decimal(cstr(value or 0))


def to_aed(amount_in_document_currency, conversion_rate) -> Decimal:
	"""Q-5 (spec_conflicts.md 1): line amounts BTAE-10 and BTAE-08 are stated in AED,
	converted with the invoice's own conversion_rate. Every line-level AED value goes
	through this function, so following the Exports example instead (document currency)
	would be a change here only. Document-level AED totals (IBT-111, BTAE-20) use
	ERPNext's posted base totals, which come from the same conversion_rate."""
	return money(dec(amount_in_document_currency) * dec(conversion_rate or 1))


@dataclass
class TypeDecision:
	code: str
	reason: str


class Mapper:
	def __init__(self, si, settings=None):
		self.si = si
		self.settings = settings or frappe.get_cached_doc(SETTINGS)
		self.errors: list[str] = []
		self.sign = -1 if si.is_return else 1

	# Entry point -------------------------------------------------------------------

	def build(self) -> EInvoice:
		si = self.si
		if not si.get("uae_einvoice_uuid"):
			frappe.throw(
				_("The invoice has no e-invoice UUID yet; it is assigned when the invoice is queued.")
			)
		self.company_row = self.settings.get_company_row(si.company)
		if not self.company_row:
			raise NotApplicable(_("Company {0} is not enabled for e-invoicing").format(si.company))
		self.customer = frappe.get_cached_doc("Customer", si.customer)
		if self.customer.get("uae_einvoice_not_applicable"):
			raise NotApplicable(_("Customer {0} is marked as e-invoicing not applicable").format(si.customer))
		self.company = frappe.get_cached_doc("Company", si.company)

		self.check_unsupported()
		self.vat_accounts = self.settings.get_vat_accounts(si.company)
		self.check_tax_rows()

		lines, allowances = self.build_lines()
		decision = decide_type(si, [line.category.code for line in lines], self.company.tax_id)
		self.check_unregistered_seller(decision.code, lines)
		flags = self.transaction_flags()
		seller = self.seller()
		buyer = self.buyer(flags, decision.code)
		subtotals, tax_amount = self.subtotals(lines, allowances)
		totals = self.totals(lines, allowances, tax_amount)

		inv = EInvoice(
			type_code=decision.code,
			number=si.name,
			uuid=si.get("uae_einvoice_uuid") or "",
			issue_date=getdate(si.posting_date),
			issue_time=None,
			currency=si.currency,
			transaction_flags=flags,
			seller=seller,
			buyer=buyer,
			tax_amount=tax_amount,
			subtotals=subtotals,
			totals=totals,
			lines=lines,
			allowances_charges=allowances,
		)
		inv.type_reason = ". ".join(filter(None, (decision.reason, self.export_reason)))
		self.header(inv)
		self.currency(inv)
		self.references(inv)
		self.payment(inv)
		self.delivery(inv, flags)
		self.check_scenario_rules(inv)

		if self.errors:
			raise MappingError(
				_("This invoice cannot be sent as a UAE e-invoice:")
				+ "<ul>"
				+ "".join(f"<li>{e}</li>" for e in self.errors)
				+ "</ul>"
			)
		return inv

	def error(self, message: str):
		self.errors.append(message)

	# Guards ------------------------------------------------------------------------

	def check_unsupported(self):
		si = self.si
		if si.get("is_debit_note"):
			self.error(_("Debit notes are not supported (PINT AE Billing has no debit note type)."))
		if frappe.get_cached_value("Company", si.company, "default_currency") != "AED":
			self.error(_("Only companies with AED as default currency are supported."))
		if any(dec(a.allocated_amount) for a in si.get("advances") or []):
			self.error(
				_(
					"A payment cannot be allocated as an advance here. An advance needs its own tax invoice: "
					"create one with the advance item, then use Deduct Advance on this invoice."
				)
			)
		if has_deductions(si) and dec(si.discount_amount):
			self.error(_("Additional discounts cannot be combined with an advance deduction."))
		if dec(si.discount_amount) and si.get("is_cash_or_non_trade_discount"):
			self.error(
				_(
					"A cash or non-trade discount does not reduce the VAT, so it is not part of the e-invoice. "
					"Untick Is Cash or Non Trade Discount, or record it when the customer pays."
				)
			)
		if dec(si.write_off_amount):
			self.error(_("Invoices with a write-off amount are not supported."))

	def check_tax_rows(self):
		if not self.vat_accounts and self.company.tax_id:  # a company without a TRN has none
			self.error(_("No VAT accounts are set for {0} in {1}.").format(self.si.company, SETTINGS))
		for tax in self.si.get("taxes") or []:
			if tax.account_head not in self.vat_accounts and dec(tax.tax_amount):
				if tax.included_in_print_rate:
					self.error(
						_("Tax row {0} ({1}): a charge cannot be included in the item prices.").format(
							tax.idx, tax.account_head
						)
					)
				elif dec(tax.tax_amount) * self.sign < 0:
					self.error(
						_(
							"Tax row {0} ({1}) is negative. Use a discount instead of a negative charge."
						).format(tax.idx, tax.account_head)
					)

	def check_unregistered_seller(self, type_code: str, lines: list[Line]):
		"""MoF guidelines 18.1.1 and 18.3.1: a company without a TRN identifies itself by its
		TIN, and cannot issue a tax invoice or charge VAT."""
		if (self.company.tax_id or "").strip():
			return
		hint = _("If the company is registered for VAT, enter its TRN in the Company's Tax ID.")
		wrong = [line for line in lines if line.category.code in REGISTERED_ONLY_CATEGORIES]
		for line in wrong:
			self.error(
				_("Row {0} is {1}, but {2} has no TRN. Use an exempt or out-of-scope VAT category.").format(
					line.id, REGISTERED_ONLY_CATEGORIES[line.category.code], self.company.name
				)
				+ " "
				+ hint
			)
		if type_code in ("380", "381") and not wrong:
			self.error(
				_("{0} has no TRN, so it cannot issue a tax invoice or tax credit note.").format(
					self.company.name
				)
				+ " "
				+ hint
			)

	# Lines -------------------------------------------------------------------------

	def build_lines(self) -> tuple[list[Line], list[AllowanceCharge]]:
		si, s = self.si, self.sign
		vat_rows = {t.name for t in si.get("taxes") or [] if t.account_head in self.vat_accounts}
		self.vat_base = {name: self.vat_row_base(name) for name in vat_rows}
		inclusive = any(t.included_in_print_rate for t in si.get("taxes") or [] if t.name in vat_rows)

		line_vat: dict[str, list[Decimal]] = defaultdict(lambda: [Decimal(0), Decimal(0)])
		self.line_taxes: dict[str, list] = defaultdict(list)
		line_taxes = item_wise_tax(si)
		item_charges: dict[tuple, Decimal] = {
			(lt.item_row, lt.tax_row): dec(lt.amount) for lt in line_taxes if lt.tax_row not in vat_rows
		}
		net_amounts = {row.name: dec(row.net_amount) for row in si.items}
		charge_vat: dict[tuple, Decimal] = defaultdict(Decimal)
		for lt in line_taxes:
			if lt.tax_row not in vat_rows:
				continue
			on_net, charge_rows = self.vat_base[lt.tax_row]
			shares = {c: item_charges.get((lt.item_row, c), Decimal(0)) for c in charge_rows}
			base = (net_amounts[lt.item_row] if on_net else Decimal(0)) + sum(shares.values())
			on_line = dec(lt.amount)
			if base:
				for charge_row, share in shares.items():
					part = dec(lt.amount) * share / base
					charge_vat[(lt.item_row, charge_row)] += part
					on_line -= part
			line_vat[lt.item_row][0] += on_line
			if on_net:
				self.line_taxes[lt.item_row].append(lt)

		lines, discount_by_category, categories = [], defaultdict(Decimal), {}
		row_categories: dict[str, TaxCategory] = {}
		self.line_vat_doc: dict[str, Decimal] = {}
		deductions = []
		for row in si.items:
			if dec(row.qty) * s < 0:
				self.error(
					_("Row {0}: a return must not mix positive and negative quantities.").format(row.idx)
				)
				continue
			category = row_categories[row.name] = self.line_category(row)
			if row.get("uae_advance_invoice"):
				deductions.append((category, dec(row.net_amount) * -s, line_vat[row.name][0] * -s))
				continue
			# ERPNext accepts a line typed without an Item; what only the Item knows is then absent.
			item = frappe.get_cached_doc("Item", row.item_code) if row.item_code else frappe._dict()
			# On a credit note ERPNext reads quantity 0 as a price reduction: the amount is the rate.
			quantity = dec(row.qty) * s or Decimal(1 if si.is_return else 0)

			line_discount = Decimal(0)
			if inclusive:
				net_amount, net_price, gross = dec(row.net_amount) * s, dec(row.net_rate), dec(row.net_rate)
			else:
				net_amount, net_price = dec(row.amount) * s, dec(row.rate)
				gross = max(dec(row.price_list_rate), net_price)
				discount = (dec(row.amount) - dec(row.net_amount)) * s
				if category.code == "AE":
					line_discount = money(discount)  # spec_conflicts.md 12: not at document level
				else:
					categories.setdefault((category.code, category.percent), category)
					discount_by_category[(category.code, category.percent)] += discount

			exact_price = price_for_amount(net_price, quantity, money(net_amount))
			gross, net_price = max(gross, exact_price), exact_price
			if inclusive:
				gross = net_price
			vat_doc = line_vat[row.name][0] * s
			vat_aed = None if category.code == "E" else to_aed(vat_doc, si.conversion_rate)
			lines.append(
				Line(
					id=str(row.idx),
					quantity=quantity,
					unit_code=self.unit_code(row),
					net_amount=money(net_amount) - line_discount,
					allowance=line_discount or None,
					allowance_reason="Discount" if line_discount else None,
					name=row.item_name,
					description=plain_text(row.description) or row.item_name,
					category=category,
					net_price=net_price,
					gross_price=gross,
					price_discount=gross - net_price,
					amount_aed=to_aed(dec(row.net_amount) * s + vat_doc, si.conversion_rate),
					vat_aed=vat_aed,
					seller_item_id=row.item_code or None,
					gtin=find_gtin(item.get("barcodes")),
					hs_code=item.get("customs_tariff_number") or None,
					item_type="G"
					if item.get("uae_item_type") == "G" and item.get("customs_tariff_number")
					else None,
					rcm_goods_type=item.get("uae_rcm_goods_type") or None,
					batch_number=row.get("batch_no") or None,
					period_start=getdate(row.service_start_date) if row.get("service_start_date") else None,
					period_end=getdate(row.service_end_date) if row.get("service_end_date") else None,
				)
			)
			self.line_vat_doc[lines[-1].id] = vat_doc  # unrounded, for the subtotals
			self.check_line(row, lines[-1], item)
		self.deduct_advances(lines, deductions)

		allowances = [
			AllowanceCharge(False, money(amount), categories[key], reason="Discount", reason_code="95")
			for key, amount in discount_by_category.items()
			if money(amount)
		]
		return lines, allowances + self.build_charges(row_categories, item_charges, charge_vat)

	def vat_row_base(self, name: str) -> tuple[bool, list[str]]:
		"""What a VAT row is calculated on: the items (True/False), and which charge rows."""
		taxes = self.si.get("taxes") or []
		row = next(t for t in taxes if t.name == name)
		if row.charge_type not in ("On Previous Row Total", "On Previous Row Amount"):
			return True, []
		previous = int(row.row_id or 0)
		covered = [
			t.name
			for t in taxes
			if t.account_head not in self.vat_accounts
			and (t.idx == previous if row.charge_type == "On Previous Row Amount" else t.idx <= previous)
		]
		return row.charge_type == "On Previous Row Total", covered

	def build_charges(self, row_categories, item_charges, charge_vat) -> list[AllowanceCharge]:
		"""Freight, surcharges and levies: the rows of the taxes table that are not VAT
		(IBG-21). When VAT is calculated on a charge, the charge follows the items: ERPNext
		spreads it over them, and each part takes the VAT category of its item. A charge
		without VAT needs its own category, because nothing on the invoice tells which."""
		charges = []
		self.charge_vat_doc: dict[tuple, Decimal] = defaultdict(Decimal)
		covered = {c for _on_net, rows in self.vat_base.values() for c in rows}
		for tax in self.si.get("taxes") or []:
			total = money(dec(tax.tax_amount_after_discount_amount) * self.sign)
			if tax.account_head in self.vat_accounts or total <= 0:
				continue
			reason = plain_text(tax.description) or tax.account_head
			if tax.name not in covered:
				code = tax.get("uae_charge_vat_category")
				if not code:
					self.error(
						_(
							"Tax row {0} ({1}): no VAT is charged on this charge. To charge VAT on it, set the VAT "
							"row below it to On Previous Row Total. If it has no VAT, choose its UAE VAT Category."
						).format(tax.idx, reason)
					)
					continue
				category = TaxCategory(code, Decimal(0) if code == "Z" else None)
				charges.append(AllowanceCharge(True, total, category, reason, charge_reason_code(reason)))
				continue

			parts: dict[tuple, list] = {}
			for row_name, category in row_categories.items():
				share = item_charges.get((row_name, tax.name), Decimal(0)) * self.sign
				vat = charge_vat.get((row_name, tax.name), Decimal(0)) * self.sign
				part = parts.setdefault(category_key(category), [category, Decimal(0), Decimal(0)])
				part[1] += share
				part[2] += vat
			spread = sum((p[1] for p in parts.values()), Decimal(0))
			if not spread:
				self.error(_("Tax row {0} ({1}) could not be spread over the items.").format(tax.idx, reason))
				continue
			if any(p[0].code == "AE" and p[1] for p in parts.values()):
				self.error(
					_(
						"Tax row {0} ({1}): charges on reverse-charge items are not supported. "
						"Add the charge as an item instead."
					).format(tax.idx, reason)
				)
				continue
			running, allocated = Decimal(0), Decimal(0)
			for category, share, vat in parts.values():
				running += share
				amount = money(total * running / spread) - allocated
				allocated += amount
				if amount:
					self.charge_vat_doc[(category.code, category.percent)] += vat
					charges.append(
						AllowanceCharge(True, amount, category, reason, charge_reason_code(reason))
					)
		return charges

	def deduct_advances(self, lines: list[Line], deductions: list[tuple]):
		"""MoF guidelines 17.1.1: show the balance on the lines, not a negative line. The
		advance is shared between the lines of its own VAT category, by their value."""
		totals: dict[tuple, list] = {}
		for category, net, vat in deductions:
			group = totals.setdefault(category_key(category), [Decimal(0), Decimal(0)])
			group[0] += net
			group[1] += vat
		reason = _("Advance payment already invoiced")
		for key, (net, vat) in totals.items():
			targets = [line for line in lines if category_key(line.category) == key and line.net_amount > 0]
			base = sum((line.net_amount for line in targets), Decimal(0))
			if net > base:
				self.error(
					_(
						"The advance of {0} is more than the {1} invoiced with the same VAT category ({2}). "
						"An advance can only be deducted from items with the VAT treatment it was invoiced with."
					).format(f"{net:,.2f}", f"{base:,.2f}", key[0])
				)
				continue
			# Rounding the running total, not each share, keeps the shares adding up exactly.
			running, allocated = Decimal(0), Decimal(0)
			for line in targets:
				running += line.net_amount
				share = money(net * running / base) - allocated
				allocated += share
				self.line_vat_doc[line.id] -= vat * line.net_amount / base
				if not share:
					continue
				line.allowance, line.allowance_reason = share, reason
				line.net_amount -= share
				line_vat = self.line_vat_doc[line.id]
				line.amount_aed = to_aed(line.net_amount + line_vat, self.si.conversion_rate)
				if line.vat_aed is not None:
					line.vat_aed = to_aed(line_vat, self.si.conversion_rate)

	def advance_invoices(self) -> list[PrecedingInvoice]:
		names = dict.fromkeys(
			row.uae_advance_invoice for row in self.si.items if row.get("uae_advance_invoice")
		)
		return [
			PrecedingInvoice(name, getdate(frappe.db.get_value("Sales Invoice", name, "posting_date")))
			for name in names
		]

	def line_category(self, row) -> TaxCategory:
		code = vat_category(row, self.si)
		if not code:
			self.error(
				_(
					"Row {0} ({1}): no UAE VAT category. Set it on the Item Tax Template or the taxes template."
				).format(row.idx, row.item_code or row.item_name)
			)
			# Nothing to compare the VAT with: more errors about this line would only confuse.
			return TaxCategory("S", UAE_STANDARD_RATE)
		percent = {"S": UAE_STANDARD_RATE, "AE": UAE_STANDARD_RATE, "Z": Decimal(0)}.get(code)
		category = TaxCategory(code, percent)
		self.check_line_vat(row, code)
		return self.with_exemption(category, row.item_tax_template, row.idx)

	def check_line_vat(self, row, code: str):
		"""Compare the VAT ERPNext actually computed for this line with its category.

		An Item Tax Template only overrides the rate for the accounts it lists. If the
		invoice's VAT row uses another account, the line falls back to that row's rate:
		with ERPNext's own UAE templates, a zero-rated item on an invoice created with
		explicit tax rows is charged 5% (docs/upstream_issues.md 1)."""
		taxes_by_name = {t.name: t for t in self.si.get("taxes") or []}
		charged = [lt for lt in self.line_taxes.get(row.name, []) if money(abs(dec(lt.amount)))]
		if code in ZERO_VAT_CATEGORIES:
			for lt in charged:
				tax = taxes_by_name.get(lt.tax_row)
				self.error(
					_(
						"Row {0} ({1}) is {2} but is charged VAT {3} by tax row {4} ({5}) at {6}%. "
						"Its Item Tax Template probably sets the rate on a different account: add {5} "
						"with 0% to the template, or use one VAT account for all categories."
					).format(
						row.idx,
						frappe.bold(row.item_code or row.item_name),
						ZERO_VAT_CATEGORIES[code],
						money(abs(dec(lt.amount))),
						tax.idx if tax else "?",
						tax.account_head if tax else lt.tax_row,
						lt.rate,
					)
				)
		elif code == "S" and dec(row.net_amount):
			# Rates, not amounts: on a very cheap line 5% rounds to nothing.
			rate = sum((dec(lt.rate) for lt in self.line_taxes.get(row.name, [])), Decimal(0))
			if rate != UAE_STANDARD_RATE:
				self.error(
					_("Row {0} ({1}) is standard rated but is charged {2}% VAT instead of 5%.").format(
						row.idx, frappe.bold(row.item_code or row.item_name), rate
					)
				)

	def with_exemption(self, category: TaxCategory, template: str | None = None, idx=None) -> TaxCategory:
		if category.code != "E" or category.exemption_reason_code:
			return category
		if template:
			code, text = frappe.get_cached_value(
				"Item Tax Template", template, ["uae_exemption_reason_code", "uae_exemption_reason"]
			)
			if code:
				return TaxCategory("E", None, code, text or codelists.load("Aligned-TaxExemptionCodes")[code])
		if idx is not None:
			self.error(
				_("Row {0}: exempt lines need a VAT Exemption Reason on their Item Tax Template.").format(idx)
			)
		return category

	def unit_code(self, row) -> str:
		code = frappe.get_cached_value("UOM", row.uom, "uae_unece_code")
		if not code:
			self.error(_("UOM {0} has no UN/ECE Unit Code. Set it on the UOM.").format(frappe.bold(row.uom)))
		elif not codelists.is_valid("UNECERec20", code):
			self.error(_("UOM {0}: {1} is not a valid UN/ECE Rec 20 code.").format(row.uom, code))
		return code or ""

	def check_line(self, row, line: Line, item):
		if line.category.code == "AE":
			if not line.gtin:
				self.error(
					_(
						"Row {0}: reverse-charge item {1} has no GTIN barcode. Add it on the Item, under Inventory > Barcodes."
					).format(row.idx, frappe.bold(row.item_code or row.item_name))
				)
			if not line.rcm_goods_type:
				self.error(
					_("Row {0}: reverse-charge item {1} needs a Reverse Charge Goods Type.").format(
						row.idx, frappe.bold(row.item_code or row.item_name)
					)
				)

	# Type and flags ----------------------------------------------------------------

	def transaction_flags(self) -> str:
		source = self.si
		if source.is_return and source.return_against and not any(source.get(f) for f in FLAG_FIELDS):
			source = frappe.get_doc("Sales Invoice", source.return_against)  # the fields are no_copy
		flags = [1 if source.get(f) else 0 for f in FLAG_FIELDS]
		flags[7] = int(self.is_export())
		return "".join(map(str, flags))

	def is_export(self) -> bool:
		"""Q-4, MoF guidelines 18.2.2: the customer's location alone does not make an export.

		The user's choice (Export / Not an Export) wins. Otherwise it is an export when the
		customer is outside the UAE, the delivery is not to a UAE address, and at least one
		line is zero rated. A credit note follows the invoice it reverses."""
		source, self.export_reason = self.si, None
		if source.get("uae_flag_export") and source.get("uae_not_export"):
			self.error(_("Tick either Export or Not an Export, not both."))
		chosen = source.get("uae_flag_export") or source.get("uae_not_export")
		if source.is_return and source.return_against and not chosen:
			source = frappe.get_doc("Sales Invoice", source.return_against)
		if source.get("uae_flag_export"):
			self.export_reason = _("Export: chosen on the invoice")
			return True
		if self.address_country(source.customer_address) in (None, UAE):
			return False
		if source.get("uae_not_export"):
			self.export_reason = _("Not an export: chosen on the invoice")
		elif self.address_country(source.get("shipping_address_name")) == UAE:
			self.export_reason = _("Not an export: delivered in the UAE")
		elif not any(vat_category(row, source) == "Z" for row in source.items):
			self.export_reason = _("Not an export: no zero rated line")
		else:
			self.export_reason = _("Export: zero rated supply to a customer outside the UAE")
			return True
		return False

	# Parties -----------------------------------------------------------------------

	def address(self, name: str | None, label: str) -> Address | None:
		if not name:
			self.error(_("{0} address is missing on the invoice.").format(label))
			return None
		a = frappe.get_cached_doc("Address", name)
		country_code = (frappe.get_cached_value("Country", a.country, "code") or "").upper()
		if a.country == UAE:
			subdivision = a.get("uae_emirate")
			if not subdivision:
				self.error(_("{0} address {1}: select the Emirate.").format(label, name))
		else:
			subdivision = a.state
			if not subdivision:
				self.error(_("{0} address {1}: State/Province is required.").format(label, name))
		for field, value in (("Address Line 1", a.address_line1), ("City", a.city)):
			if not value:
				self.error(_("{0} address {1}: {2} is required.").format(label, name, field))
		return Address(
			line1=a.address_line1 or "",
			line2=a.address_line2 or None,
			city=a.city or "",
			postal_zone=a.pincode or None,
			subdivision=subdivision or "",
			country=country_code,
		)

	def address_country(self, name: str | None) -> str | None:
		return frappe.get_cached_value("Address", name, "country") if name else None

	def seller(self) -> Party:
		c = self.company
		trn = (c.tax_id or "").strip()
		tin = c.get("uae_tin") or (tin_from_trn(trn) if trn else "")
		if trn and not is_valid_trn(trn):
			self.error(_("Company Tax ID {0} is not a valid TRN.").format(trn))
		if not is_valid_tin(tin):
			self.error(
				_("Company {0} needs a TRN (Tax ID) or, if it is not registered for VAT, a UAE TIN.").format(
					c.name
				)
			)
		if not c.get("uae_legal_reg_id") or not c.get("uae_legal_reg_type"):
			self.error(_("Company {0}: set the Legal Registration Type and Number.").format(c.name))
		return Party(
			name=c.company_name,
			endpoint_id=tin,
			address=self.address(self.si.company_address, _("Company")),
			vat_id=trn or None,
			tax_registration_id=None if trn else tin,
			legal_id=c.get("uae_legal_reg_id"),
			legal_id_type=c.get("uae_legal_reg_type"),
			legal_authority=self.legal_authority(c),
			contact=Contact(None, c.phone_no or None, c.email or None),
		)

	def legal_authority(self, doc) -> str | None:
		if doc.get("uae_legal_reg_type") == "PAS" and doc.get("uae_passport_country"):
			return (frappe.get_cached_value("Country", doc.uae_passport_country, "code") or "").upper()
		if doc.get("uae_legal_reg_type") == "TL" and not doc.get("uae_legal_reg_authority"):
			self.error(_("{0}: Licence Issuing Authority is required for a trade licence.").format(doc.name))
		return doc.get("uae_legal_reg_authority") or None

	def buyer(self, flags: str, type_code: str) -> Party:
		cu, si = self.customer, self.si
		address = self.address(si.customer_address, _("Customer"))
		in_uae = self.address_country(si.customer_address) == UAE
		vat_id = (si.tax_id or cu.tax_id or "").strip() or None
		if vat_id and in_uae and not is_valid_trn(vat_id):
			self.error(_("Customer Tax ID {0} is not a valid TRN.").format(vat_id))

		endpoint = (cu.get("uae_peppol_endpoint") or "").strip()
		scheme = cu.get("uae_peppol_scheme") or "0235"
		if flags[1] == "1":
			endpoint, scheme = ENDPOINT_DEEMED_SUPPLY, "0235"  # Q-7
		elif not endpoint:
			endpoint, scheme = (ENDPOINT_EXPORT if flags[7] == "1" else ENDPOINT_NOT_ONBOARDED), "0235"

		identifier = cu.get("uae_tin") or (tin_from_trn(vat_id) if vat_id and in_uae else None)
		# ibr-180-ae / ibr-183-ae: under scheme 0235 a legal ID needs one of the UAE types
		# (TL, EID, PAS, CD), so an ID without a type (e.g. a foreign registration) is not sent.
		# MoF guidelines 18.2.1 call the type optional for foreign buyers (spec_conflicts.md 11).
		legal_id = cu.get("uae_legal_reg_id") if cu.get("uae_legal_reg_type") else None
		if type_code in ("480", "81") and not legal_id:
			self.error(
				_(
					"Customer {0}: Legal Registration Type and Number are required on commercial invoices."
				).format(cu.name)
			)
		# ibr-135-ae, which exports are exempt from.
		if flags[7] == "0" and scheme == "0235" and not is_valid_tin(endpoint) and not (identifier or vat_id):
			self.error(
				_(
					"Customer {0}: enter their tax number in Tax ID (or UAE TIN). It is required when the "
					"e-invoice cannot be addressed to the customer directly and is not an export."
				).format(cu.name)
			)
		return Party(
			name=si.customer_name,
			endpoint_id=endpoint,
			endpoint_scheme=scheme,
			address=address,
			vat_id=vat_id,
			identifier=identifier,
			legal_id=legal_id,
			legal_id_type=cu.get("uae_legal_reg_type") if legal_id else None,
			legal_authority=self.legal_authority(cu) if legal_id else None,
		)

	# Tax and totals ----------------------------------------------------------------

	def subtotals(self, lines: list[Line], allowances: list[AllowanceCharge]):
		groups: dict[tuple, dict] = {}
		for line in lines:
			key = (line.category.code, line.category.percent)
			g = groups.setdefault(key, {"category": line.category, "taxable": Decimal(0), "tax": Decimal(0)})
			g["taxable"] += line.net_amount
			g["tax"] += self.line_vat_doc.get(line.id, Decimal(0))
		for ac in allowances:
			key = (ac.category.code, ac.category.percent)
			group = groups.setdefault(
				key, {"taxable": Decimal(0), "tax": Decimal(0), "category": ac.category}
			)
			group["taxable"] += ac.amount if ac.is_charge else -ac.amount
		for key, vat in self.charge_vat_doc.items():
			groups[key]["tax"] += vat

		subtotals = [
			TaxSubtotal(money(g["taxable"]), money(g["tax"]), g["category"]) for g in groups.values()
		]

		# Make IBT-110 equal ERPNext's VAT total exactly, by moving a rounding difference of
		# up to 0.02 onto the largest group; anything bigger is blocked (decision: VAT rounding).
		erpnext_vat = money(
			sum(
				dec(t.tax_amount_after_discount_amount)
				for t in self.si.get("taxes") or []
				if t.account_head in self.vat_accounts
			)
			* self.sign
		)
		ours = sum((st.tax_amount for st in subtotals), Decimal(0))
		difference = erpnext_vat - ours
		if difference and subtotals:
			if abs(difference) > SUBTOTAL_TOLERANCE:
				self.error(
					_(
						"VAT built from the lines ({0}) differs from ERPNext's VAT total ({1}) by more than 0.02."
					).format(ours, erpnext_vat)
				)
			else:
				max(subtotals, key=lambda st: st.taxable_amount).tax_amount += difference

		for st in subtotals:
			if st.category.code == "S" and not self.errors:  # else the cause was already named
				expected = money(st.taxable_amount * st.category.percent / 100)
				if abs(expected - st.tax_amount) > SUBTOTAL_TOLERANCE:
					self.error(
						_(
							"VAT for {0}% lines is {1}, but {2} x {0}% = {3}. The difference exceeds the 0.02 the "
							"validator allows. See the user guide on tax rounding."
						).format(st.category.percent, st.tax_amount, st.taxable_amount, expected)
					)
		return subtotals, erpnext_vat if subtotals else Decimal(0)

	def totals(self, lines: list[Line], allowances: list[AllowanceCharge], tax_amount: Decimal) -> Totals:
		si, s = self.si, self.sign
		line_extension = sum((line.net_amount for line in lines), Decimal(0))
		allowance_total = sum((a.amount for a in allowances if not a.is_charge), Decimal(0))
		charge_total = sum((a.amount for a in allowances if a.is_charge), Decimal(0))
		tax_exclusive = line_extension - allowance_total + charge_total
		tax_inclusive = tax_exclusive + tax_amount

		own_total = money(dec(si.net_total) + dec(si.total_taxes_and_charges)) * s
		if abs(own_total - money(dec(si.grand_total) * s)) > CENT:  # docs/upstream_issues.md 2
			self.error(
				_(
					"ERPNext's own total does not add up: net total plus taxes is {0}, but the Grand Total is {1}. "
					"This happens when a discount on the Grand Total is combined with a fixed charge. "
					"Set Apply Additional Discount On to Net Total."
				).format(own_total, money(dec(si.grand_total) * s))
			)
		elif not self.errors and abs(tax_inclusive - money(dec(si.grand_total) * s)) > CENT:
			self.error(
				_("Total with VAT ({0}) does not match the invoice Grand Total ({1}).").format(
					tax_inclusive, money(dec(si.grand_total) * s)
				)
			)
		prepaid = None
		if si.is_pos:
			prepaid = money((dec(si.paid_amount) - dec(si.change_amount)) * s) or None
		rounding = None if si.disable_rounded_total else (money(dec(si.rounding_adjustment) * s) or None)
		payable = tax_inclusive - (prepaid or 0) + (rounding or 0)
		return Totals(
			line_extension=line_extension,
			tax_exclusive=tax_exclusive,
			tax_inclusive=tax_inclusive,
			payable=payable,
			allowance_total=allowance_total or None,
			charge_total=charge_total or None,
			prepaid=prepaid,
			rounding=rounding,
		)

	# Header, currency, references, payment, delivery --------------------------------

	def header(self, inv: EInvoice):
		si = self.si
		notes = [n for n in (plain_text(si.remarks),) if n and n not in DEFAULT_REMARKS]
		rcm_types = sorted(
			{line.rcm_goods_type for line in inv.lines if line.category.code == "AE" and line.rcm_goods_type}
		)
		if rcm_types:
			names = codelists.load("GoodsType")
			notes.append(
				"Reverse charge applies (VAT payable by the recipient) on: "
				+ ", ".join(names.get(t, t) for t in rcm_types)
			)  # Q-19
		if not si.is_return and (advances := self.advance_invoices()):
			notes.append(
				"Balance after advance payments already invoiced: " + ", ".join(a.id for a in advances)
			)
		inv.note = "\n".join(notes) or None
		if si.get("uae_vat_point_date") and not inv.is_credit_note:
			inv.vat_point_date = getdate(si.uae_vat_point_date)
		if si.get("from_date") or si.get("to_date"):
			inv.period_start = getdate(si.from_date) if si.from_date else None
			inv.period_end = getdate(si.to_date) if si.to_date else None
		inv.billing_frequency = si.get("uae_billing_frequency") or None
		inv.buyer_reference = si.po_no or None
		inv.order_reference = si.po_no or None
		orders = {row.sales_order for row in si.items if row.get("sales_order")}
		inv.sales_order_reference = orders.pop() if len(orders) == 1 else None
		inv.customs_reference = si.get("uae_customs_ref") or None
		inv.project_reference = si.get("project") or None
		inv.beneficiary_id = si.get("uae_beneficiary_id") or None
		if inv.transaction_flags[0] == "1" and not inv.beneficiary_id:
			# MoF guidelines 10.4 #1: usually the customer is the beneficiary.
			inv.beneficiary_id = inv.buyer.vat_id or inv.buyer.identifier or inv.buyer.legal_id
		inv.principal_id = si.get("uae_principal_trn") or None

	def currency(self, inv: EInvoice):
		si, s = self.si, self.sign
		if si.currency == "AED":
			return
		inv.tax_currency = "AED"
		inv.exchange_rate = dec(si.conversion_rate).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)
		inv.tax_amount_aed = money(
			sum(
				dec(t.base_tax_amount_after_discount_amount)
				for t in si.get("taxes") or []
				if t.account_head in self.vat_accounts
			)
			* s
		)
		inv.total_incl_vat_aed = money(dec(si.base_grand_total) * s)

	def references(self, inv: EInvoice):
		si = self.si
		# ibr-055-ae: a VD (volume discount) credit note must NOT carry a preceding invoice
		# reference; the rule's text says "except", but its test forbids it (spec_conflicts.md 7).
		if si.return_against and not (si.is_return and si.get("uae_credit_reason") == "VD"):
			inv.preceding_invoices = [
				PrecedingInvoice(
					si.return_against,
					getdate(frappe.db.get_value("Sales Invoice", si.return_against, "posting_date")),
				)
			]
		elif not si.is_return:
			inv.preceding_invoices = self.advance_invoices()
		if inv.is_credit_note:
			inv.credit_reason_code = si.get("uae_credit_reason") or None
			if not inv.credit_reason_code:
				self.error(_("Select a Credit Note Reason."))
			elif inv.credit_reason_code != "VD" and not inv.preceding_invoices:
				self.error(_("A credit note must reference the original invoice (Return Against)."))

	def payment(self, inv: EInvoice):
		si = self.si
		if inv.is_credit_note or inv.transaction_flags[1] == "1":
			return  # ibr-191-ae and ibr-127-ae do not apply
		if inv.totals.payable > 0:
			inv.due_date = getdate(si.due_date) if si.due_date else None
			if not inv.due_date:
				self.error(_("Payment Due Date is required."))
		if si.is_pos:
			for p in si.get("payments") or []:
				if not dec(p.amount):
					continue
				code = frappe.get_cached_value("Mode of Payment", p.mode_of_payment, "uae_payment_means_code")
				if not code:
					self.error(
						_("Mode of Payment {0} has no UAE Payment Means Code.").format(p.mode_of_payment)
					)
				inv.payment_means.append(PaymentMeans(code or "", name=p.mode_of_payment))
		if not inv.payment_means:
			code = self.company_row.default_payment_means_code
			if not code:
				self.error(_("Set a Default Payment Means for {0} in {1}.").format(si.company, SETTINGS))
			account_id = None
			if self.company_row.bank_account:
				iban, number = frappe.db.get_value(
					"Bank Account", self.company_row.bank_account, ["iban", "bank_account_no"]
				)
				account_id = iban or number
			if code == "30" and not account_id:
				self.error(_("The payee bank account needs an IBAN or account number."))
			inv.payment_means.append(PaymentMeans(code or "", payment_id=si.name, account_id=account_id))
		if si.payment_terms_template:
			inv.payment_terms_note = si.payment_terms_template

	def delivery(self, inv: EInvoice, flags: str):
		si = self.si
		address = None
		if si.get("shipping_address_name") and si.shipping_address_name != si.customer_address:
			address = self.address(si.shipping_address_name, _("Shipping"))
		elif flags[6] == "1" or (flags[7] == "1" and self.address_country(si.customer_address) != UAE):
			address = inv.buyer.address  # ibr-142-ae / ibr-152-ae need a delivery address
		incoterm = si.get("incoterm") or None
		if address or incoterm:
			inv.delivery = Delivery(address=address, incoterms=incoterm)

	def check_scenario_rules(self, inv: EInvoice):
		# ERPNext has no profit margin scheme: it would charge VAT on the full price.
		if inv.transaction_flags[2] == "1":
			self.error(_("The Margin Scheme is not supported: ERPNext cannot calculate VAT on the margin."))
		if inv.type_code in ("480", "81"):  # ibr-157-ae
			for index in (1, 3):
				if inv.transaction_flags[index] == "1":
					self.error(
						_("{0} needs a tax invoice: at least one line must be taxable.").format(
							frappe.bold(frappe.get_meta("Sales Invoice").get_label(FLAG_FIELDS[index]))
						)
					)
		if inv.transaction_flags[0] == "1" and not inv.beneficiary_id:
			self.error(
				_(
					"Free zone supplies need a Beneficiary TRN/TIN. The customer's own number is used when they "
					"are the beneficiary, but this customer has none."
				)
			)
		if inv.transaction_flags[5] == "1" and not inv.principal_id:
			self.error(_("Disclosed agent billing needs the Principal TRN."))
		if inv.transaction_flags[5] == "1" and inv.principal_id:
			if not is_valid_trn(inv.principal_id):
				self.error(_("Principal TRN {0} is not a valid TRN.").format(inv.principal_id))
			elif inv.principal_id == inv.seller.vat_id:  # ibr-176-ae
				self.error(_("The Principal TRN must not be your own TRN."))
		if inv.transaction_flags[3] == "1" and not (inv.period_start or inv.period_end):
			self.error(_("Summary invoices need the invoicing period (From Date / To Date)."))
		if inv.billing_frequency and not (inv.period_start or inv.period_end):  # ibr-co-19
			self.error(_("A Billing Frequency needs the invoicing period (From Date / To Date)."))
		if inv.billing_frequency == "OTH" and not inv.note:
			self.error(_("Billing frequency 'Other' must be explained in Remarks."))
		if any(line.category.code == "AE" for line in inv.lines) and not inv.buyer.vat_id:
			self.error(_("Reverse charge requires the customer's TRN."))


def charge_reason_code(reason: str) -> str:
	"""UNCL7161: FC freight service, ABK miscellaneous. The text says what the charge is."""
	words = ("freight", "shipping", "delivery", "transport", "courier")
	return "FC" if any(word in reason.lower() for word in words) else "ABK"


def category_key(category: TaxCategory) -> tuple:
	return category.code, category.percent, category.exemption_reason_code


def vat_category(row, si) -> str | None:
	"""The VAT category set on the line's Item Tax Template, else on the taxes template."""
	code = None
	if row.item_tax_template:
		code = frappe.get_cached_value("Item Tax Template", row.item_tax_template, "uae_vat_category")
	if not code and si.taxes_and_charges:
		code = frappe.get_cached_value(
			"Sales Taxes and Charges Template", si.taxes_and_charges, "uae_default_vat_category"
		)
	return code


def decide_type(si, line_categories: list[str], company_trn: str | None) -> TypeDecision:
	"""Q-3. Returns the PINT AE type code and a human-readable reason."""
	override = si.get("uae_invoice_type_override")
	if si.is_return:
		original = (
			frappe.db.get_value("Sales Invoice", si.return_against, "uae_invoice_type_code")
			if si.return_against
			else None
		)
		if override:
			if override not in ("381", "81"):
				frappe.throw(_("A return can only be overridden to 381 or 81."))
			return TypeDecision(override, _("Manual override"))
		if original in ("380", "480"):
			code = "381" if original == "380" else "81"
			return TypeDecision(
				code, _("Original invoice {0} was sent as {1}").format(si.return_against, original)
			)
		as_invoice = frappe._dict({**si.as_dict(), "is_return": 0, "uae_invoice_type_override": None})
		base = decide_type(as_invoice, line_categories, company_trn)
		code = "381" if base.code == "380" else "81"
		return TypeDecision(code, base.reason)

	if override:
		if override not in ("380", "480"):
			frappe.throw(_("An invoice can only be overridden to 380 or 480."))
		return TypeDecision(override, _("Manual override"))
	# MoF guidelines 18.3.1: the VAT treatment of the supplies decides, not the registration
	# alone. An unregistered seller's taxable lines are blocked by check_unregistered_seller.
	if not any(c in TAXABLE_CATEGORIES for c in line_categories):
		return TypeDecision("480", _("All lines are exempt or out of scope"))
	if not is_valid_trn(company_trn):
		return TypeDecision("480", _("No VAT is charged, because the company has no TRN"))
	return TypeDecision("380", _("VAT-registered seller with at least one taxable line"))


def build(si, settings=None) -> EInvoice:
	return Mapper(si, settings).build()
