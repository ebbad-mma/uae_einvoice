"""PINT AE UBL XML -> EInvoice model, for inbound documents.

Lenient by design: a received document is stored and shown even when something is
missing, so absent optional values become None instead of raising. Validation of
the XML itself is done separately (validation.validate).

Pure Python (lxml), no frappe import.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation

from lxml import etree

from uae_einvoice.einvoice.model import (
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

NS = {
	"cac": "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2",
	"cbc": "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2",
}


class ParseError(ValueError):
	pass


def _text(node, path: str) -> str | None:
	found = node.find(path, NS) if node is not None else None
	if found is None or found.text is None:
		return None
	return found.text.strip() or None


def _dec(node, path: str) -> Decimal | None:
	value = _text(node, path)
	try:
		number = Decimal(value) if value is not None else None
	except InvalidOperation:
		return None
	return number if number is None or number.is_finite() else None


def _date(node, path: str) -> date | None:
	value = _text(node, path)
	try:
		return date.fromisoformat(value) if value else None
	except ValueError:
		return None


def _address(node) -> Address:
	return Address(
		line1=_text(node, "cbc:StreetName") or "",
		line2=_text(node, "cbc:AdditionalStreetName"),
		city=_text(node, "cbc:CityName") or "",
		postal_zone=_text(node, "cbc:PostalZone"),
		subdivision=_text(node, "cbc:CountrySubentity") or "",
		country=_text(node, "cac:Country/cbc:IdentificationCode") or "",
	)


def _party(party) -> Party:
	endpoint = party.find("cbc:EndpointID", NS) if party is not None else None
	vat_id = tax_registration_id = None
	for scheme in party.findall("cac:PartyTaxScheme", NS) if party is not None else []:
		if (_text(scheme, "cac:TaxScheme/cbc:ID") or "").upper() == "VAT":
			vat_id = _text(scheme, "cbc:CompanyID")
		else:
			tax_registration_id = _text(scheme, "cbc:CompanyID")
	legal = party.find("cac:PartyLegalEntity/cbc:CompanyID", NS) if party is not None else None
	return Party(
		name=_text(party, "cac:PartyLegalEntity/cbc:RegistrationName")
		or _text(party, "cac:PartyName/cbc:Name")
		or "",
		endpoint_id=(endpoint.text or "").strip() if endpoint is not None else "",
		endpoint_scheme=endpoint.get("schemeID", "") if endpoint is not None else "",
		address=_address(party.find("cac:PostalAddress", NS) if party is not None else None),
		vat_id=vat_id,
		tax_registration_id=tax_registration_id,
		identifier=_text(party, "cac:PartyIdentification/cbc:ID"),
		legal_id=(legal.text or "").strip() if legal is not None else None,
		legal_id_type=legal.get("schemeAgencyID") if legal is not None else None,
		legal_authority=legal.get("schemeAgencyName") if legal is not None else None,
		contact=Contact(
			_text(party, "cac:Contact/cbc:Name"),
			_text(party, "cac:Contact/cbc:Telephone"),
			_text(party, "cac:Contact/cbc:ElectronicMail"),
		)
		if party is not None and party.find("cac:Contact", NS) is not None
		else None,
	)


def _category(node) -> TaxCategory:
	return TaxCategory(
		code=_text(node, "cbc:ID") or "",
		percent=_dec(node, "cbc:Percent"),
		exemption_reason_code=_text(node, "cbc:TaxExemptionReasonCode"),
		exemption_reason=_text(node, "cbc:TaxExemptionReason"),
	)


def _line(node, is_credit_note: bool) -> Line:
	qty_tag = "cbc:CreditedQuantity" if is_credit_note else "cbc:InvoicedQuantity"
	qty_node = node.find(qty_tag, NS)
	item = node.find("cac:Item", NS)
	price = node.find("cac:Price", NS)
	net_price = _dec(price, "cbc:PriceAmount") or Decimal(0)
	gross = _dec(price, "cac:AllowanceCharge/cbc:BaseAmount") or net_price
	gtin_node = item.find("cac:StandardItemIdentification/cbc:ID", NS) if item is not None else None
	return Line(
		id=_text(node, "cbc:ID") or "",
		quantity=_dec(node, qty_tag) or Decimal(0),
		unit_code=qty_node.get("unitCode", "") if qty_node is not None else "",
		net_amount=_dec(node, "cbc:LineExtensionAmount") or Decimal(0),
		name=_text(item, "cbc:Name") or "",
		description=_text(item, "cbc:Description") or "",
		category=_category(item.find("cac:ClassifiedTaxCategory", NS))
		if item is not None
		else TaxCategory(""),
		net_price=net_price,
		gross_price=gross,
		price_discount=_dec(price, "cac:AllowanceCharge/cbc:Amount") or Decimal(0),
		base_quantity=_dec(price, "cbc:BaseQuantity") or Decimal(1),
		amount_aed=_dec(node, "cac:ItemPriceExtension/cbc:Amount") or Decimal(0),
		vat_aed=_dec(node, "cac:ItemPriceExtension/cac:TaxTotal/cbc:TaxAmount"),
		seller_item_id=_text(item, "cac:SellersItemIdentification/cbc:ID"),
		gtin=(gtin_node.text or "").strip()
		if gtin_node is not None and gtin_node.get("schemeID") == "0160"
		else None,
		hs_code=_text(item, "cac:CommodityClassification/cbc:ItemClassificationCode"),
		item_type=_text(item, "cac:CommodityClassification/cbc:CommodityCode"),
		rcm_goods_type=_text(item, "cac:CommodityClassification/cbc:NatureCode"),
		note=_text(node, "cbc:Note"),
	)


def parse(xml: bytes) -> EInvoice:
	try:
		root = etree.fromstring(xml, etree.XMLParser(resolve_entities=False, no_network=True))
	except (etree.XMLSyntaxError, ValueError) as e:
		raise ParseError(f"Not well-formed XML: {e}") from e
	if root.getroottree().docinfo.doctype:
		raise ParseError("The document has a DOCTYPE, which UBL does not allow")
	kind = etree.QName(root).localname
	if kind not in ("Invoice", "CreditNote"):
		raise ParseError(f"Not a UBL Invoice or CreditNote: <{kind}>")
	is_credit_note = kind == "CreditNote"
	currency = _text(root, "cbc:DocumentCurrencyCode") or ""

	tax_amount, tax_amount_aed, subtotals = Decimal(0), None, []
	for total in root.findall("cac:TaxTotal", NS):
		amount = total.find("cbc:TaxAmount", NS)
		if amount is None:
			continue
		if amount.get("currencyID") == currency:
			tax_amount = _dec(total, "cbc:TaxAmount") or Decimal(0)
			for sub in total.findall("cac:TaxSubtotal", NS):
				subtotals.append(
					TaxSubtotal(
						_dec(sub, "cbc:TaxableAmount") or Decimal(0),
						_dec(sub, "cbc:TaxAmount") or Decimal(0),
						_category(sub.find("cac:TaxCategory", NS)),
					)
				)
		else:
			tax_amount_aed = _dec(total, "cbc:TaxAmount")

	totals_node = root.find("cac:LegalMonetaryTotal", NS)
	totals = Totals(
		line_extension=_dec(totals_node, "cbc:LineExtensionAmount") or Decimal(0),
		tax_exclusive=_dec(totals_node, "cbc:TaxExclusiveAmount") or Decimal(0),
		tax_inclusive=_dec(totals_node, "cbc:TaxInclusiveAmount") or Decimal(0),
		payable=_dec(totals_node, "cbc:PayableAmount") or Decimal(0),
		allowance_total=_dec(totals_node, "cbc:AllowanceTotalAmount"),
		charge_total=_dec(totals_node, "cbc:ChargeTotalAmount"),
		prepaid=_dec(totals_node, "cbc:PrepaidAmount"),
		rounding=_dec(totals_node, "cbc:PayableRoundingAmount"),
	)
	line_tag = "cac:CreditNoteLine" if is_credit_note else "cac:InvoiceLine"
	return EInvoice(
		type_code=_text(root, "cbc:CreditNoteTypeCode" if is_credit_note else "cbc:InvoiceTypeCode") or "",
		number=_text(root, "cbc:ID") or "",
		uuid=_text(root, "cbc:UUID") or "",
		issue_date=_date(root, "cbc:IssueDate") or date.today(),
		due_date=_date(root, "cbc:DueDate"),
		currency=currency,
		tax_currency=_text(root, "cbc:TaxCurrencyCode"),
		exchange_rate=_dec(root, "cac:TaxExchangeRate/cbc:CalculationRate"),
		transaction_flags=_text(root, "cbc:ProfileExecutionID") or "",
		note=_text(root, "cbc:Note"),
		seller=_party(root.find("cac:AccountingSupplierParty/cac:Party", NS)),
		buyer=_party(root.find("cac:AccountingCustomerParty/cac:Party", NS)),
		tax_amount=tax_amount,
		tax_amount_aed=tax_amount_aed,
		subtotals=subtotals,
		totals=totals,
		lines=[_line(node, is_credit_note) for node in root.findall(line_tag, NS)],
		preceding_invoices=[
			PrecedingInvoice(_text(ref, "cbc:ID") or "", _date(ref, "cbc:IssueDate"))
			for ref in root.findall("cac:BillingReference/cac:InvoiceDocumentReference", NS)
		],
		credit_reason_code=_text(root, "cac:DiscrepancyResponse/cbc:ResponseCode"),
		allowances_charges=[
			AllowanceCharge(
				is_charge=(_text(ac, "cbc:ChargeIndicator") or "").lower() == "true",
				amount=_dec(ac, "cbc:Amount") or Decimal(0),
				category=_category(ac.find("cac:TaxCategory", NS)),
				reason=_text(ac, "cbc:AllowanceChargeReason"),
				reason_code=_text(ac, "cbc:AllowanceChargeReasonCode"),
			)
			for ac in root.findall("cac:AllowanceCharge", NS)
		],
		order_reference=_text(root, "cac:OrderReference/cbc:ID"),
		sales_order_reference=_text(root, "cac:OrderReference/cbc:SalesOrderID"),
		buyer_reference=_text(root, "cbc:BuyerReference"),
		vat_point_date=_date(root, "cbc:TaxPointDate"),
		period_start=_date(root, "cac:InvoicePeriod/cbc:StartDate"),
		period_end=_date(root, "cac:InvoicePeriod/cbc:EndDate"),
		billing_frequency=_text(root, "cac:InvoicePeriod/cbc:Description"),
		customs_reference=_text(root, "cac:StatementDocumentReference/cbc:ID"),
		project_reference=_text(root, "cac:ProjectReference/cbc:ID"),
		beneficiary_id=_text(root, "cac:BuyerCustomerParty/cac:Party/cac:PartyIdentification/cbc:ID"),
		principal_id=_text(root, "cac:SellerSupplierParty/cac:Party/cac:PartyIdentification/cbc:ID"),
		total_incl_vat_aed=_aed_total(root),
		delivery=_delivery(root.find("cac:Delivery", NS)),
		payment_means=[
			PaymentMeans(
				code=_text(pm, "cbc:PaymentMeansCode") or "",
				name=pm.find("cbc:PaymentMeansCode", NS).get("name")
				if pm.find("cbc:PaymentMeansCode", NS) is not None
				else None,
				payment_id=_text(pm, "cbc:PaymentID"),
				account_id=_text(pm, "cac:PayeeFinancialAccount/cbc:ID"),
				account_name=_text(pm, "cac:PayeeFinancialAccount/cbc:Name"),
			)
			for pm in root.findall("cac:PaymentMeans", NS)
		],
		payment_terms_note=_text(root, "cac:PaymentTerms/cbc:Note"),
	)


def _aed_total(root) -> Decimal | None:
	for ref in root.findall("cac:AdditionalDocumentReference", NS):
		if _text(ref, "cbc:DocumentTypeCode") == "aedtotal-incl-vat":
			# Usually a plain number; the official examples prefix "AED " (spec_conflicts.md 2).
			value = (_text(ref, "cbc:DocumentDescription") or "").replace("AED", "").strip()
			try:
				return Decimal(value)
			except InvalidOperation:
				return None
	return None


def _delivery(node) -> Delivery | None:
	if node is None:
		return None
	address = node.find("cac:DeliveryLocation/cac:Address", NS)
	return Delivery(
		address=_address(address) if address is not None else None,
		party_name=_text(node, "cac:DeliveryParty/cac:PartyName/cbc:Name"),
		actual_date=_date(node, "cbc:ActualDeliveryDate"),
		incoterms=_text(node, "cac:DeliveryTerms/cbc:ID"),
	)
