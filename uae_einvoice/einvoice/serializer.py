"""EInvoice model -> PINT AE UBL 2.1 XML.

Element order follows the UBL 2.1 XSD sequences, which differ between Invoice and
CreditNote: in a CreditNote, TaxPointDate comes before the type code, and
document-level AllowanceCharge comes after TaxExchangeRate.

Pure Python (lxml), no frappe import.
"""

from __future__ import annotations

import re
from dataclasses import replace
from datetime import date, time
from decimal import ROUND_HALF_UP, Decimal

from lxml import etree

from uae_einvoice.einvoice.model import (
	CUSTOMIZATION_ID,
	MAX_PRICE_PLACES,
	PROFILE_ID,
	VAT,
	Address,
	AllowanceCharge,
	EInvoice,
	Line,
	Party,
	TaxCategory,
)

NS_INVOICE = "urn:oasis:names:specification:ubl:schema:xsd:Invoice-2"
NS_CREDIT_NOTE = "urn:oasis:names:specification:ubl:schema:xsd:CreditNote-2"
NS_CAC = "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2"
NS_CBC = "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2"

UAE_UTC_OFFSET = "+04:00"
GTIN_SCHEME = "0160"
TWO_PLACES = Decimal("0.01")
# Characters XML 1.0 cannot contain. They get into ERPNext by pasting from PDFs and Excel.
NOT_XML = re.compile("[^\t\n\r\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")


# Formatting -----------------------------------------------------------------------


def fmt_amount(value: Decimal) -> str:
	return str(Decimal(value).quantize(TWO_PLACES, rounding=ROUND_HALF_UP))


def fmt_decimal(value: Decimal, max_places: int = 6) -> str:
	"""Quantities, prices, percentages and rates: no exponent, no trailing zeros."""
	quantum = Decimal(1).scaleb(-max_places)
	text = format(Decimal(value).quantize(quantum, rounding=ROUND_HALF_UP).normalize(), "f")
	return text


def fmt_date(value: date) -> str:
	return value.isoformat()


def fmt_time(value: time) -> str:
	return value.replace(microsecond=0, tzinfo=None).isoformat() + UAE_UTC_OFFSET


# Element helpers ------------------------------------------------------------------


def cbc(parent, tag: str, text, /, **attrs):
	"""Add a cbc element, or nothing when text is None/empty. Positional-only parameters,
	so XML attributes such as name= can be passed as keywords."""
	text = "" if text is None else NOT_XML.sub("", str(text))
	if not text:
		return None
	el = etree.SubElement(parent, f"{{{NS_CBC}}}{tag}", {k: v for k, v in attrs.items() if v})
	el.text = text
	return el


def cac(parent, name: str):
	return etree.SubElement(parent, f"{{{NS_CAC}}}{name}")


def amount(parent, name: str, value: Decimal | None, currency: str):
	if value is None:
		return None
	return cbc(parent, name, fmt_amount(value), currencyID=currency)


# Building blocks ------------------------------------------------------------------


def add_address(parent, tag: str, address: Address):
	el = cac(parent, tag)
	cbc(el, "StreetName", address.line1)
	cbc(el, "AdditionalStreetName", address.line2)
	cbc(el, "CityName", address.city)
	cbc(el, "PostalZone", address.postal_zone)
	cbc(el, "CountrySubentity", address.subdivision)
	if address.line3:
		cbc(cac(el, "AddressLine"), "Line", address.line3)
	cbc(cac(el, "Country"), "IdentificationCode", address.country)


def add_tax_scheme(parent, scheme_id: str = VAT):
	cbc(cac(parent, "TaxScheme"), "ID", scheme_id)


def add_tax_category(parent, tag: str, category: TaxCategory):
	el = cac(parent, tag)
	cbc(el, "ID", category.code)
	if category.percent is not None:
		cbc(el, "Percent", fmt_decimal(category.percent, 2))
	cbc(el, "TaxExemptionReasonCode", category.exemption_reason_code)
	cbc(el, "TaxExemptionReason", category.exemption_reason)
	add_tax_scheme(el)


def add_party(parent, tag: str, party: Party, *, is_seller: bool):
	party_el = cac(cac(parent, tag), "Party")
	cbc(party_el, "EndpointID", party.endpoint_id, schemeID=party.endpoint_scheme)
	if party.identifier:
		pid = cac(party_el, "PartyIdentification")
		cbc(pid, "ID", party.identifier, schemeID=party.identifier_scheme)
	add_address(party_el, "PostalAddress", party.address)
	if party.vat_id:
		pts = cac(party_el, "PartyTaxScheme")
		cbc(pts, "CompanyID", party.vat_id)
		add_tax_scheme(pts, VAT)
	if is_seller and party.tax_registration_id:
		pts = cac(party_el, "PartyTaxScheme")
		cbc(pts, "CompanyID", party.tax_registration_id)
		add_tax_scheme(pts, party.tax_registration_scheme)
	legal = cac(party_el, "PartyLegalEntity")
	cbc(legal, "RegistrationName", party.name)
	cbc(
		legal,
		"CompanyID",
		party.legal_id,
		schemeAgencyID=party.legal_id_type,
		schemeAgencyName=party.legal_authority,
	)
	if party.contact and any((party.contact.name, party.contact.telephone, party.contact.email)):
		contact = cac(party_el, "Contact")
		cbc(contact, "Name", party.contact.name)
		cbc(contact, "Telephone", party.contact.telephone)
		cbc(contact, "ElectronicMail", party.contact.email)


def add_allowance_charge(parent, ac: AllowanceCharge, currency: str):
	el = cac(parent, "AllowanceCharge")
	cbc(el, "ChargeIndicator", "true" if ac.is_charge else "false")
	cbc(el, "AllowanceChargeReasonCode", ac.reason_code)
	cbc(el, "AllowanceChargeReason", ac.reason)
	amount(el, "Amount", ac.amount, currency)
	category = ac.category
	if category.code == "E" and category.percent is None:
		category = replace(category, percent=Decimal(0))  # aligned-ibrp-e-06 and e-07
	elif category.code == "AE":
		category = replace(category, percent=Decimal(0))  # aligned-ibrp-ae-06 and ae-07; lines say 5
	add_tax_category(el, "TaxCategory", category)


def add_line(parent, line: Line, inv: EInvoice):
	tag, qty_tag = (
		("CreditNoteLine", "CreditedQuantity") if inv.is_credit_note else ("InvoiceLine", "InvoicedQuantity")
	)
	el = cac(parent, tag)
	cbc(el, "ID", line.id)
	cbc(el, "Note", line.note)
	cbc(el, qty_tag, fmt_decimal(line.quantity), unitCode=line.unit_code)
	amount(el, "LineExtensionAmount", line.net_amount, inv.currency)
	if line.period_start or line.period_end:
		period = cac(el, "InvoicePeriod")
		cbc(period, "StartDate", line.period_start and fmt_date(line.period_start))
		cbc(period, "EndDate", line.period_end and fmt_date(line.period_end))
	if line.allowance:
		allowance = cac(el, "AllowanceCharge")
		cbc(allowance, "ChargeIndicator", "false")
		cbc(allowance, "AllowanceChargeReason", line.allowance_reason)
		amount(allowance, "Amount", line.allowance, inv.currency)

	item = cac(el, "Item")
	cbc(item, "Description", line.description)
	cbc(item, "Name", line.name)
	if line.seller_item_id:
		cbc(cac(item, "SellersItemIdentification"), "ID", line.seller_item_id)
	if line.gtin:
		cbc(cac(item, "StandardItemIdentification"), "ID", line.gtin, schemeID=GTIN_SCHEME)
	if line.origin_country:
		cbc(cac(item, "OriginCountry"), "IdentificationCode", line.origin_country)
	if line.rcm_goods_type or line.item_type or line.hs_code:
		cc = cac(item, "CommodityClassification")
		cbc(cc, "NatureCode", line.rcm_goods_type)
		cbc(cc, "CommodityCode", line.item_type)
		cbc(cc, "ItemClassificationCode", line.hs_code, listID="HS" if line.hs_code else None)
	add_tax_category(item, "ClassifiedTaxCategory", line.category)
	if line.batch_number:
		cbc(cac(cac(item, "ItemInstance"), "LotIdentification"), "LotNumberID", line.batch_number)

	price = cac(el, "Price")
	cbc(price, "PriceAmount", fmt_decimal(line.net_price, MAX_PRICE_PLACES), currencyID=inv.currency)
	cbc(price, "BaseQuantity", fmt_decimal(line.base_quantity), unitCode=line.unit_code)
	price_ac = cac(price, "AllowanceCharge")
	cbc(price_ac, "ChargeIndicator", "false")
	cbc(price_ac, "Amount", fmt_decimal(line.price_discount, MAX_PRICE_PLACES), currencyID=inv.currency)
	cbc(price_ac, "BaseAmount", fmt_decimal(line.gross_price, MAX_PRICE_PLACES), currencyID=inv.currency)

	ext = cac(el, "ItemPriceExtension")
	amount(ext, "Amount", line.amount_aed, "AED")
	if line.vat_aed is not None:
		amount(cac(ext, "TaxTotal"), "TaxAmount", line.vat_aed, "AED")


# Document -------------------------------------------------------------------------


def to_xml(inv: EInvoice) -> bytes:
	ns = NS_CREDIT_NOTE if inv.is_credit_note else NS_INVOICE
	root_tag = "CreditNote" if inv.is_credit_note else "Invoice"
	root = etree.Element(f"{{{ns}}}{root_tag}", nsmap={None: ns, "cac": NS_CAC, "cbc": NS_CBC})
	cur = inv.currency

	cbc(root, "CustomizationID", CUSTOMIZATION_ID)
	cbc(root, "ProfileID", PROFILE_ID)
	cbc(root, "ProfileExecutionID", inv.transaction_flags)
	cbc(root, "ID", inv.number)
	cbc(root, "UUID", inv.uuid)
	cbc(root, "IssueDate", fmt_date(inv.issue_date))
	cbc(root, "IssueTime", inv.issue_time and fmt_time(inv.issue_time))
	if inv.is_credit_note:
		cbc(root, "TaxPointDate", inv.vat_point_date and fmt_date(inv.vat_point_date))
		cbc(root, "CreditNoteTypeCode", inv.type_code)
		cbc(root, "Note", inv.note)
	else:
		cbc(root, "DueDate", inv.due_date and fmt_date(inv.due_date))
		cbc(root, "InvoiceTypeCode", inv.type_code)
		cbc(root, "Note", inv.note)
		cbc(root, "TaxPointDate", inv.vat_point_date and fmt_date(inv.vat_point_date))
	cbc(root, "DocumentCurrencyCode", cur)
	cbc(root, "TaxCurrencyCode", inv.tax_currency)
	cbc(root, "BuyerReference", inv.buyer_reference)

	if inv.period_start or inv.period_end or inv.billing_frequency:
		period = cac(root, "InvoicePeriod")
		cbc(period, "StartDate", inv.period_start and fmt_date(inv.period_start))
		cbc(period, "EndDate", inv.period_end and fmt_date(inv.period_end))
		cbc(period, "Description", inv.billing_frequency)
	if inv.is_credit_note and inv.credit_reason_code:
		cbc(cac(root, "DiscrepancyResponse"), "ResponseCode", inv.credit_reason_code)
	# UBL requires OrderReference/ID, so the sales order (IBT-014) is only sent alongside
	# a purchase order reference (IBT-013); no placeholder ID is invented.
	if inv.order_reference:
		order = cac(root, "OrderReference")
		cbc(order, "ID", inv.order_reference)
		cbc(order, "SalesOrderID", inv.sales_order_reference)
	for preceding in inv.preceding_invoices:
		ref = cac(cac(root, "BillingReference"), "InvoiceDocumentReference")
		cbc(ref, "ID", preceding.id)
		cbc(ref, "IssueDate", preceding.issue_date and fmt_date(preceding.issue_date))
	if inv.despatch_reference:
		cbc(cac(root, "DespatchDocumentReference"), "ID", inv.despatch_reference)

	def statement_reference():
		if inv.customs_reference:
			cbc(cac(root, "StatementDocumentReference"), "ID", inv.customs_reference)

	if not inv.is_credit_note:
		statement_reference()
	if inv.total_incl_vat_aed is not None:
		ref = cac(root, "AdditionalDocumentReference")
		cbc(ref, "ID", "AED")
		cbc(ref, "DocumentTypeCode", "aedtotal-incl-vat")
		cbc(ref, "DocumentDescription", fmt_amount(inv.total_incl_vat_aed))
	if inv.is_credit_note:
		statement_reference()
	if inv.project_reference and not inv.is_credit_note:
		cbc(cac(root, "ProjectReference"), "ID", inv.project_reference)

	add_party(root, "AccountingSupplierParty", inv.seller, is_seller=True)
	add_party(root, "AccountingCustomerParty", inv.buyer, is_seller=False)
	if inv.beneficiary_id:
		party = cac(cac(root, "BuyerCustomerParty"), "Party")
		cbc(cac(party, "PartyIdentification"), "ID", inv.beneficiary_id)
	if inv.principal_id:
		party = cac(cac(root, "SellerSupplierParty"), "Party")
		cbc(cac(party, "PartyIdentification"), "ID", inv.principal_id)

	if inv.delivery:
		d = inv.delivery
		delivery = cac(root, "Delivery")
		cbc(delivery, "ActualDeliveryDate", d.actual_date and fmt_date(d.actual_date))
		if d.address:
			add_address(cac(delivery, "DeliveryLocation"), "Address", d.address)
		if d.party_name:
			cbc(cac(cac(delivery, "DeliveryParty"), "PartyName"), "Name", d.party_name)
		if d.incoterms:
			# The syntax binding gives schemeID "incoterms"; the Exports example uses "Incoterms".
			cbc(cac(delivery, "DeliveryTerms"), "ID", d.incoterms, schemeID="incoterms")

	for pm in inv.payment_means:
		el = cac(root, "PaymentMeans")
		cbc(el, "PaymentMeansCode", pm.code, name=pm.name)
		cbc(el, "PaymentID", pm.payment_id)
		if pm.account_id:
			account = cac(el, "PayeeFinancialAccount")
			cbc(account, "ID", pm.account_id)
			cbc(account, "Name", pm.account_name)
	if inv.payment_terms_note:
		cbc(cac(root, "PaymentTerms"), "Note", inv.payment_terms_note)

	def exchange_rate():
		if inv.exchange_rate is not None:
			rate = cac(root, "TaxExchangeRate")
			cbc(rate, "SourceCurrencyCode", cur)
			cbc(rate, "TargetCurrencyCode", inv.tax_currency or "AED")
			cbc(rate, "CalculationRate", fmt_decimal(inv.exchange_rate, 6))

	def allowances_charges():
		for ac in inv.allowances_charges:
			add_allowance_charge(root, ac, cur)

	if inv.is_credit_note:
		exchange_rate()
		allowances_charges()
	else:
		allowances_charges()
		exchange_rate()

	tax_total = cac(root, "TaxTotal")
	amount(tax_total, "TaxAmount", inv.tax_amount, cur)
	cbc(tax_total, "TaxIncludedIndicator", "false")
	for st in inv.subtotals:
		sub = cac(tax_total, "TaxSubtotal")
		amount(sub, "TaxableAmount", st.taxable_amount, cur)
		amount(sub, "TaxAmount", st.tax_amount, cur)
		add_tax_category(sub, "TaxCategory", st.category)
	if inv.tax_amount_aed is not None:
		amount(cac(root, "TaxTotal"), "TaxAmount", inv.tax_amount_aed, inv.tax_currency or "AED")

	t = inv.totals
	totals = cac(root, "LegalMonetaryTotal")
	amount(totals, "LineExtensionAmount", t.line_extension, cur)
	amount(totals, "TaxExclusiveAmount", t.tax_exclusive, cur)
	amount(totals, "TaxInclusiveAmount", t.tax_inclusive, cur)
	amount(totals, "AllowanceTotalAmount", t.allowance_total, cur)
	amount(totals, "ChargeTotalAmount", t.charge_total, cur)
	amount(totals, "PrepaidAmount", t.prepaid, cur)
	amount(totals, "PayableRoundingAmount", t.rounding, cur)
	amount(totals, "PayableAmount", t.payable, cur)

	for line in inv.lines:
		add_line(root, line, inv)

	return etree.tostring(root, xml_declaration=True, encoding="UTF-8", pretty_print=True)
