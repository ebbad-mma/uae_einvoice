"""Golden files for XML built from ERPNext invoices.

Values that change on every run (document names, dates, UUIDs) are replaced with fixed
placeholders, then the XML is compared byte for byte with tests/golden/<name>.xml. The
same file is used on v15 and v16, so a difference between versions is caught as well.

To regenerate after an intended change, run the tests with UAE_EINVOICE_UPDATE_GOLDEN=1
and review the diff in git before committing.
"""

from __future__ import annotations

import difflib
import os
import re
from pathlib import Path

from lxml import etree

GOLDEN_DIR = Path(__file__).parent / "golden"
NS = {
	"cac": "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2",
	"cbc": "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2",
}

# XPath -> placeholder. Paths are relative to the document root.
VOLATILE = {
	"cbc:ID": "{DOCUMENT_NUMBER}",
	"cbc:UUID": "{UUID}",
	"cbc:IssueDate": "{ISSUE_DATE}",
	"cbc:DueDate": "{DUE_DATE}",
	"cac:BillingReference/cac:InvoiceDocumentReference/cbc:ID": "{PRECEDING_NUMBER}",
	"cac:BillingReference/cac:InvoiceDocumentReference/cbc:IssueDate": "{PRECEDING_DATE}",
	"cac:PaymentMeans/cbc:PaymentID": "{DOCUMENT_NUMBER}",
}


def normalise(xml: bytes) -> str:
	root = etree.fromstring(xml, etree.XMLParser(remove_blank_text=True))
	for path, placeholder in VOLATILE.items():
		for el in root.xpath(path, namespaces=NS):
			el.text = placeholder
	for el in root.xpath("cbc:Note", namespaces=NS):  # names of advance invoices
		el.text = re.sub(r"ACC-SINV-\d+-\d+", "{PRECEDING_NUMBER}", el.text)
	return etree.tostring(root, encoding="unicode", pretty_print=True)


def check(name: str, xml: bytes) -> str | None:
	"""Return a unified diff when the XML differs from the golden file, else None."""
	actual = normalise(xml)
	path = GOLDEN_DIR / f"{name}.xml"
	if os.environ.get("UAE_EINVOICE_UPDATE_GOLDEN") or not path.exists():
		GOLDEN_DIR.mkdir(exist_ok=True)
		path.write_text(actual)
		if not os.environ.get("UAE_EINVOICE_UPDATE_GOLDEN"):
			return f"Golden file {path.name} did not exist and was created; review it and rerun."
		return None
	expected = path.read_text()
	if actual == expected:
		return None
	return "".join(
		difflib.unified_diff(
			expected.splitlines(keepends=True),
			actual.splitlines(keepends=True),
			fromfile=f"golden/{path.name}",
			tofile="generated",
		)
	)
