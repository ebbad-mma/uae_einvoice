"""Validate PINT AE XML: UBL 2.1 XSD, then the two PINT AE Schematrons.

The Schematrons are run from the precompiled XSLT shipped with PINT AE 1.0.4. They
need XSLT 2.0, so Saxon (saxonche) is used; lxml only supports XSLT 1.0.

Pure Python, no frappe import.
"""

from __future__ import annotations

import threading
from dataclasses import asdict, dataclass, field
from functools import cache
from pathlib import Path

from lxml import etree

RESOURCES = Path(__file__).parent.parent / "resources"
XSD_INVOICE = RESOURCES / "ubl21" / "xsd" / "maindoc" / "UBL-Invoice-2.1.xsd"
XSD_CREDIT_NOTE = RESOURCES / "ubl21" / "xsd" / "maindoc" / "UBL-CreditNote-2.1.xsd"
SCHEMATRONS = (
	RESOURCES / "pint_ae" / "schematron" / "PINT-UBL-validation-preprocessed.xslt",
	RESOURCES / "pint_ae" / "schematron" / "PINT-jurisdiction-aligned-rules.xslt",
)
SVRL = "{http://purl.oclc.org/dsdl/svrl}"


@dataclass
class Finding:
	rule_id: str
	severity: str  # fatal, warning, information; "xsd" errors are fatal
	message: str
	location: str = ""


@dataclass
class ValidationReport:
	findings: list[Finding] = field(default_factory=list)

	@property
	def errors(self) -> list[Finding]:
		return [f for f in self.findings if f.severity in ("fatal", "error")]

	@property
	def passed(self) -> bool:
		return not self.errors

	def as_dict(self) -> dict:
		return {"passed": self.passed, "findings": [asdict(f) for f in self.findings]}


@cache
def _schema(path: Path) -> etree.XMLSchema:
	return etree.XMLSchema(etree.parse(str(path)))


_saxon_local = threading.local()


def _schematron_executables():
	"""Compiled once per thread: Saxon processors are not shared across threads."""
	if not hasattr(_saxon_local, "executables"):
		from saxonche import PySaxonProcessor

		proc = PySaxonProcessor(license=False)
		xslt = proc.new_xslt30_processor()
		_saxon_local.proc = proc
		_saxon_local.executables = [xslt.compile_stylesheet(stylesheet_file=str(p)) for p in SCHEMATRONS]
	return _saxon_local.proc, _saxon_local.executables


def validate_xsd(xml: bytes) -> list[Finding]:
	try:
		doc = etree.fromstring(xml)
	except etree.XMLSyntaxError as e:
		return [Finding("xml-syntax", "fatal", str(e))]
	is_credit_note = etree.QName(doc).localname == "CreditNote"
	schema = _schema(XSD_CREDIT_NOTE if is_credit_note else XSD_INVOICE)
	if schema.validate(doc):
		return []
	return [Finding("ubl-xsd", "fatal", e.message, f"line {e.line}") for e in schema.error_log]


def validate_schematron(xml: bytes) -> list[Finding]:
	proc, executables = _schematron_executables()
	node = proc.parse_xml(xml_text=xml.decode("utf-8"))
	findings = []
	for executable in executables:
		svrl = executable.transform_to_string(xdm_node=node)
		for failed in etree.fromstring(svrl.encode("utf-8")).iter(
			f"{SVRL}failed-assert", f"{SVRL}successful-report"
		):
			text = failed.find(f"{SVRL}text")
			findings.append(
				Finding(
					rule_id=failed.get("id") or "",
					severity=failed.get("flag") or "fatal",
					message=" ".join((text.text or "").split()) if text is not None else "",
					location=failed.get("location") or "",
				)
			)
	return findings


def validate(xml: bytes) -> ValidationReport:
	"""XSD first; Schematron only runs on schema-valid XML, as its rules assume the structure."""
	findings = validate_xsd(xml)
	if not findings:
		findings = validate_schematron(xml)
	return ValidationReport(findings)
