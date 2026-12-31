"""Plain words for the PINT AE rules.

HELP covers the mistakes people are most likely to make. Every other rule falls back
to the official text with its field codes removed.
"""

import re

HELP = {
	# Who is selling and buying
	"ibr-132-ae": "Check the tax registration number (TRN). It has 15 digits, starts with 1 and ends with 03.",
	"ibr-134-ae": "Add the seller's TRN.",
	"ibr-135-ae": "Add the buyer's TRN, or another number that identifies the buyer.",
	"ibr-103-ae": "Reverse charge needs a VAT-registered buyer. Add the buyer's TRN.",
	"ibr-148-ae": "The seller's tax identification number (TIN) has 10 digits and starts with 1.",
	"ibr-177-ae": "Add the seller's TRN, or the TIN if the seller is not registered for VAT.",
	"ibr-136-ae": "Add the buyer's registration number, for example the trade licence number.",
	"ibr-149-ae": "Add the buyer's trade licence number, Emirates ID or passport number.",
	"ibr-150-ae": "Add the seller's trade licence number, Emirates ID or passport number.",
	"ibr-101-ae": "Name the authority that issued the buyer's trade licence, for example Dubai Economy and Tourism.",
	"ibr-172-ae": "Name the authority that issued the seller's trade licence, for example Dubai Economy and Tourism.",
	"ibr-173-ae": "Say what the seller's registration number is: TL (trade licence), EID (Emirates ID), PAS (passport) or CD (cabinet decision).",
	"ibr-181-ae": "Say what the seller's registration number is: TL (trade licence), EID (Emirates ID), PAS (passport) or CD (cabinet decision).",
	"ibr-180-ae": "Say what the buyer's registration number is: TL (trade licence), EID (Emirates ID), PAS (passport) or CD (cabinet decision).",
	"ibr-183-ae": "Say what the buyer's registration number is: TL (trade licence), EID (Emirates ID), PAS (passport) or CD (cabinet decision).",
	"ibr-080": "Add the buyer's electronic address. For a UAE business it is 0235 and the 10-digit TIN.",
	"ibr-081": "Add the seller's electronic address. For a UAE business it is 0235 and the 10-digit TIN.",
	"ibr-006": "Add the seller's legal name.",
	"ibr-007": "Add the buyer's legal name.",
	# Addresses
	"ibr-128-ae": "Write the emirate as a code: AUH, DXB, SHJ, AJM, UAQ, RAK or FUJ. For example DXB, not Dubai.",
	"emirate-code": "Write the emirate as a code: AUH, DXB, SHJ, AJM, UAQ, RAK or FUJ. For example DXB, not Dubai.",
	"ibr-143-ae": "Complete the seller's address: street, city and emirate.",
	"ibr-144-ae": "Complete the buyer's address: street, city and emirate or region.",
	"ibr-142-ae": "Complete the delivery address: street, city, emirate or region, and country.",
	"ibr-152-ae": "An export needs a full delivery address outside the UAE: street, city, region and country.",
	# Dates and payment
	"ibr-127-ae": "Add the date by which the invoice must be paid.",
	"ibr-073": "Write dates as year-month-day, for example 2027-07-01.",
	"ibr-141-ae": "The VAT date must be before the invoice date. If they are the same, leave it out.",
	"ibr-138-ae": "A summary invoice must say which period it covers.",
	"ibr-191-ae": "Say how the invoice is paid, for example 10 for cash or 30 for a bank transfer.",
	"ibr-192-ae": "For a bank transfer, add the account number or IBAN.",
	# Credit notes
	"ibr-055-ae": "A credit note must name the invoice it corrects.",
	"ibr-158-ae": "Say why the credit note was issued, using a code from the official reason list.",
	"ibr-001-ae": "Use a credit note reason code from the official list.",
	# Currency
	"ibr-159-ae": "The invoice is not in dirhams, so add the exchange rate to AED.",
	"ibr-002-ae": "Round the exchange rate to at most 6 decimal places.",
	"ibr-140-ae": "The VAT currency must be AED.",
	"ibr-053": "Add the total VAT in the VAT currency (AED).",
	# Items and lines
	"ibr-125-ae": "Every line needs a description as well as a name.",
	"ibr-126-ae": "Every line needs a price before discount, and the quantity that price is for (usually 1).",
	"ibr-104-ae": "Every line needs its VAT and its total in AED.",
	"ibr-194-ae": "Every line needs its total including VAT.",
	"ibr-184-ae": "Add the HS code of the goods.",
	"ibr-185-ae": "Add the service accounting code (SAC) of the service.",
	"ibr-186-ae": "Add both the HS code and the service accounting code (SAC).",
	"ibr-174-ae": "Reverse-charge items need the product's barcode number (GTIN).",
	"ibr-166-ae": "Say which kind of reverse-charge goods or services this is, using the official list.",
	"ibr-006-ae": "Choose the kind of reverse-charge goods or services from the official list.",
	"ibr-167-ae": "Give the reason why the line is exempt from VAT, using the official code list.",
	"ibr-145-ae": "Every line needs a VAT category, for example S for the standard 5% rate.",
	"ibr-196-ae": "Exports need the delivery terms (Incoterms), for example FOB or CIF.",
	"ibr-193-ae": "Add a unique identifier (UUID) to the invoice.",
	"ibr-154-ae": "Add the transaction type: 8 digits of 0 and 1. An ordinary invoice is 00000000.",
	"ibr-007-ae": "A free zone invoice must name the beneficiary.",
	"ibr-137-ae": "An agent's invoice must give the TRN of the principal.",
	"ibr-cl-23": "Use an official unit code, for example H87 for piece, KGM for kilogram or HUR for hour.",
	"ibr-079": "Remove empty fields. Leave a field out if it has no value.",
	# Sums
	"ibr-147-ae": "The line total does not match quantity × price, less discounts and plus charges.",
	"ibr-131-ae": "The discount amount does not match its percentage.",
	"ibr-146-ae": "The charge amount does not match its percentage.",
	"ibr-co-10": "The line totals do not add up to the subtotal.",
	"ibr-co-11": "The discounts do not add up to the total discount.",
	"ibr-co-12": "The charges do not add up to the total of charges.",
	"ibr-co-13": "The total before VAT is not the subtotal, less discounts, plus charges.",
	"ibr-co-14": "The VAT amounts do not add up to the total VAT.",
	"ibr-co-15": "The total before VAT plus the VAT does not equal the total with VAT.",
	"ibr-co-16": "The amount due is not the total with VAT, less what was already paid, plus rounding.",
	# VAT summary
	"aligned-ibrp-045": "Every row of the VAT summary needs the amount before VAT.",
	"aligned-ibrp-046": "Every row of the VAT summary needs its VAT amount.",
	"aligned-ibrp-047": "Every row of the VAT summary needs a VAT category, for example S for the standard 5% rate.",
	"aligned-ibrp-048": "Every row of the VAT summary needs its rate, unless it is exempt or outside VAT.",
	"aligned-ibrp-032": "The discount on the whole invoice needs a VAT category, for example S.",
	"aligned-ibrp-037": "The charge on the whole invoice needs a VAT category, for example S.",
	"aligned-ibrp-s-01": "The invoice has standard-rated lines, but the VAT summary has no row for them.",
	"aligned-ibrp-z-01": "The invoice has zero-rated lines, so the VAT summary needs exactly one row for them.",
	"aligned-ibrp-e-01": "The invoice has exempt lines, so the VAT summary needs exactly one row for them.",
	"aligned-ibrp-o-01": "The invoice has lines outside VAT, so the VAT summary needs exactly one row for them.",
	"aligned-ibrp-ae-01-ae": "The invoice has reverse-charge lines, but the VAT summary has no row for them.",
	"aligned-ibrp-s-08": "The standard-rated amount in the VAT summary does not match the lines, discounts and charges.",
	"aligned-ibrp-z-08": "The zero-rated amount in the VAT summary does not match the lines, discounts and charges.",
	"aligned-ibrp-e-08": "The exempt amount in the VAT summary does not match the lines, discounts and charges.",
	"aligned-ibrp-o-08": "The amount outside VAT in the VAT summary does not match the lines, discounts and charges.",
	"ibr-122-ae": "This document type is outside VAT, so its lines, discounts and charges must be too.",
	"ibr-123-ae": "Every line needs its VAT amount, once, unless the document is outside VAT.",
	"ibr-133-ae": "The tax scheme must be written as VAT.",
	"ibr-139-ae": "Use a VAT category code from the official list, for example S, Z, E, AE or O.",
	"ibr-151-ae": "A tax invoice cannot contain only exempt or outside-VAT lines. Use a commercial invoice (480) instead.",
	"ibr-162-ae": "The seller does not charge VAT under reverse charge, so the line's VAT must be 0.",
	"ibr-165-ae": "The line is zero rated, so its VAT must be 0.",
	"ibr-176-ae": "The seller and the principal cannot have the same TRN.",
	# Other
	"ibr-008": "Add the seller's address.",
	"ibr-009": "Add the seller's country code, for example AE.",
	"ibr-010": "Add the buyer's address.",
	"ibr-011": "Add the buyer's country code, for example AE.",
	"ibr-025": "Every line needs the name of the item.",
	"ibr-026": "Every line needs a price.",
	"ibr-027": "A price cannot be negative. For money back, issue a credit note.",
	"ibr-057": "The delivery address needs a country code, for example AE.",
	"ibr-084": "The VAT total and the VAT total in AED must both be positive or both be negative.",
	"ibr-126": "All amounts must be in the currency of the invoice, except the ones that are in AED for VAT.",
	"ibr-153-ae": "The exchange rate must go from the invoice currency to AED.",
	"ibr-175-ae": "The invoice is not in dirhams, so its VAT total and its total also have to be given in AED.",
	"ibr-cl-01": "Use a valid document type: 380 tax invoice, 480 commercial invoice, 381 or 81 credit note.",
	"ibr-cl-03": "Use a three-letter currency code, for example AED.",
	"ibr-cl-04": "Use a three-letter currency code, for example AED.",
	"ibr-cl-05": "Use a three-letter currency code, for example AED.",
	"ibr-cl-14": "Use a two-letter country code, for example AE.",
	"ibr-cl-15": "Use a two-letter country code for the origin, for example AE.",
	"ibr-cl-16": "Use an official payment code, for example 10 for cash or 30 for a bank transfer.",
	"ibr-cl-19": "Use an official discount reason code, for example 95 for a discount.",
	"ibr-cl-20": "Use an official charge reason code, for example FC for freight.",
	"rules-stopped": "An amount is missing, most likely in the VAT summary, so some rules could not be checked.",
	# Form of the file
	"aligned-ibrp-001-ae": "The file must say it is a UAE invoice. Set CustomizationID to urn:peppol:pint:billing-1@ae-1.",
	"ibr-001": "The file must say it is a UAE invoice. Set CustomizationID to urn:peppol:pint:billing-1@ae-1.",
	"aligned-ibrp-002-ae": "Set ProfileID to urn:peppol:bis:billing.",
	"ibr-076": "Set ProfileID to urn:peppol:bis:billing.",
	"xml-syntax": "This is not a complete XML file. Upload the XML from your software, not the PDF.",
	"xml-doctype": "Remove the DOCTYPE line at the top of the file. E-invoices must not have one.",
	"ubl-xsd": "A field is missing, misspelt, in the wrong place or has a value of the wrong kind.",
}

_CODES = re.compile(r"\s*[\[(]\s*(?:ib[tg]|btae|bt|bg)\s*-[^\])]*[\])]", re.I)
_NAMESPACE = re.compile(r"\{[^}]*\}")


def official(rule_id: str, message: str) -> str:
	"""The rule's own words, without the leading rule number and the XML namespaces."""
	message = _NAMESPACE.sub("", message)
	return message.removeprefix(f"[{rule_id}]").lstrip(" -")


def explain(rule_id: str, message: str) -> str:
	return HELP.get(rule_id) or _CODES.sub("", official(rule_id, message)).replace(" MUST ", " must ")
