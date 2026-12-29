"""Intermediate model of a PINT AE invoice or credit note.

The mapping layer fills it from ERPNext documents; the serializer turns it into UBL XML.
It holds values exactly as they go into the XML: amounts are Decimals already in the
right currency and sign (credit notes carry positive amounts), and codes are PINT AE
codes. Field comments give the PINT AE business term (see docs/field_mapping.md).

Pure Python, no frappe import.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, time
from decimal import Decimal

MAX_PRICE_PLACES = 10  # unit prices; enough for a line of a million units
CUSTOMIZATION_ID = "urn:peppol:pint:billing-1@ae-1"  # IBT-024
PROFILE_ID = "urn:peppol:bis:billing"  # IBT-023
ENDPOINT_SCHEME = "0235"  # IBT-034-1
VAT = "VAT"

INVOICE_TYPES = ("380", "480")
CREDIT_NOTE_TYPES = ("381", "81")


@dataclass
class Address:
	line1: str  # IBT-035 / 050 / 075
	city: str  # IBT-037 / 052 / 077
	subdivision: str  # IBT-039 / 054 / 079 (emirate code for AE)
	country: str  # IBT-040 / 055 / 080 (ISO 3166 alpha-2)
	line2: str | None = None  # IBT-036 / 051 / 076
	line3: str | None = None  # IBT-162 / 163 / 165
	postal_zone: str | None = None  # IBT-038 / 053 / 078


@dataclass
class Contact:
	name: str | None = None
	telephone: str | None = None
	email: str | None = None


@dataclass
class Party:
	"""Seller (IBG-04) or buyer (IBG-07)."""

	name: str  # IBT-027 / IBT-044 registration name
	endpoint_id: str  # IBT-034 / IBT-049
	address: Address
	endpoint_scheme: str = ENDPOINT_SCHEME
	vat_id: str | None = None  # IBT-031 / IBT-048 (TRN)
	tax_registration_id: str | None = None  # IBT-032, seller only (TIN)
	tax_registration_scheme: str = "TIN"
	identifier: str | None = None  # IBT-046 buyer identifier
	identifier_scheme: str | None = None
	legal_id: str | None = None  # IBT-030 / IBT-047
	legal_id_type: str | None = None  # BTAE-15 / BTAE-16: TL, EID, PAS, CD
	legal_authority: str | None = None  # BTAE-12 / BTAE-11, or passport country BTAE-18 / BTAE-19
	contact: Contact | None = None


@dataclass
class TaxCategory:
	code: str  # S, Z, E, O, AE, N
	percent: Decimal | None = None  # omitted for E and O
	exemption_reason_code: str | None = None
	exemption_reason: str | None = None


@dataclass
class AllowanceCharge:
	"""Document-level allowance (IBG-20) or charge (IBG-21)."""

	is_charge: bool
	amount: Decimal
	category: TaxCategory
	reason: str | None = None
	reason_code: str | None = None


@dataclass
class TaxSubtotal:
	"""VAT breakdown (IBG-23)."""

	taxable_amount: Decimal  # IBT-116
	tax_amount: Decimal  # IBT-117
	category: TaxCategory  # IBT-118 / IBT-119


@dataclass
class PaymentMeans:
	code: str  # IBT-081, UNCL4461
	name: str | None = None  # IBT-082
	payment_id: str | None = None  # IBT-083
	account_id: str | None = None  # IBT-084
	account_name: str | None = None  # IBT-085


@dataclass
class Delivery:
	address: Address | None = None  # IBG-15
	party_name: str | None = None  # IBT-070
	actual_date: date | None = None  # IBT-072
	incoterms: str | None = None  # BTAE-22


@dataclass
class Line:
	id: str  # IBT-126
	quantity: Decimal  # IBT-129
	unit_code: str  # IBT-130
	net_amount: Decimal  # IBT-131
	name: str  # IBT-153
	description: str  # IBT-154
	category: TaxCategory  # IBG-30
	net_price: Decimal  # IBT-146
	gross_price: Decimal  # IBT-148
	price_discount: Decimal  # IBT-147
	amount_aed: Decimal  # BTAE-10, line amount payable in AED (includes VAT)
	vat_aed: Decimal | None  # BTAE-08, omitted for category E (ibr-163-ae)
	base_quantity: Decimal = Decimal(1)  # IBT-149
	allowance: Decimal | None = None  # IBT-136
	allowance_reason: str | None = None  # IBT-139
	seller_item_id: str | None = None  # IBT-155
	gtin: str | None = None  # IBT-157 with scheme 0160
	item_type: str | None = None  # BTAE-13: G, S, B
	hs_code: str | None = None  # IBT-158 with listID HS
	rcm_goods_type: str | None = None  # BTAE-09
	origin_country: str | None = None  # IBT-159
	batch_number: str | None = None  # BTAE-24
	period_start: date | None = None  # IBT-134
	period_end: date | None = None  # IBT-135
	note: str | None = None  # IBT-127


@dataclass
class Totals:
	"""Document totals (IBG-22), in document currency."""

	line_extension: Decimal  # IBT-106
	tax_exclusive: Decimal  # IBT-109
	tax_inclusive: Decimal  # IBT-112
	payable: Decimal  # IBT-115
	allowance_total: Decimal | None = None  # IBT-107
	charge_total: Decimal | None = None  # IBT-108
	prepaid: Decimal | None = None  # IBT-113
	rounding: Decimal | None = None  # IBT-114


@dataclass
class PrecedingInvoice:
	id: str  # IBT-025
	issue_date: date | None = None  # IBT-026


@dataclass
class EInvoice:
	type_code: str  # IBT-003
	number: str  # IBT-001
	uuid: str  # BTAE-07
	issue_date: date  # IBT-002
	currency: str  # IBT-005
	transaction_flags: str  # BTAE-02, 8 characters of 0/1
	seller: Party
	buyer: Party
	tax_amount: Decimal  # IBT-110, document currency
	subtotals: list[TaxSubtotal]
	totals: Totals
	lines: list[Line]
	issue_time: time | None = None  # IBT-168 (serialized with +04:00)
	due_date: date | None = None  # IBT-009
	note: str | None = None  # IBT-022
	vat_point_date: date | None = None  # IBT-007
	tax_currency: str | None = None  # IBT-006, "AED" when currency is not AED
	exchange_rate: Decimal | None = None  # BTAE-04
	tax_amount_aed: Decimal | None = None  # IBT-111
	total_incl_vat_aed: Decimal | None = None  # BTAE-20
	buyer_reference: str | None = None  # IBT-010
	order_reference: str | None = None  # IBT-013
	sales_order_reference: str | None = None  # IBT-014
	preceding_invoices: list[PrecedingInvoice] = field(default_factory=list)  # IBG-03
	credit_reason_code: str | None = None  # BTAE-03 (credit notes)
	period_start: date | None = None  # IBT-073
	period_end: date | None = None  # IBT-074
	billing_frequency: str | None = None  # BTAE-06
	despatch_reference: str | None = None  # IBT-016
	customs_reference: str | None = None  # BTAE-21
	project_reference: str | None = None  # IBT-011
	beneficiary_id: str | None = None  # BTAE-01
	principal_id: str | None = None  # BTAE-14
	delivery: Delivery | None = None  # IBG-13
	payment_means: list[PaymentMeans] = field(default_factory=list)  # IBG-16
	payment_terms_note: str | None = None  # IBT-020
	allowances_charges: list[AllowanceCharge] = field(default_factory=list)

	# Not serialized: why type_code was chosen, shown on the Sales Invoice.
	type_reason: str | None = None

	@property
	def is_credit_note(self) -> bool:
		return self.type_code in CREDIT_NOTE_TYPES
