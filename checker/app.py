"""A public page that checks a UAE e-invoice (PINT AE XML) and explains the mistakes.

Uses the same validation as the ERPNext app. Uploaded files are checked in memory: they
are not written to disk or to the log. Settings (all optional) are environment variables:
CHECKER_CONTACT_URL, CHECKER_CONTACT_LABEL, HOST, PORT.
"""

import io
import os
import re
from pathlib import Path

from flask import Flask, Request, abort, render_template, request, send_from_directory
from lxml import etree
from plain import explain, official

from uae_einvoice.einvoice.parser import ParseError, parse
from uae_einvoice.einvoice.validation import Finding, validate

HERE = Path(__file__).parent
MAX_BYTES = 1024 * 1024
MAX_SHOWN = 50
SAMPLES = {"correct": "correct.xml", "mistakes": "with_mistakes.xml"}
EMIRATES = {"AUH", "DXB", "SHJ", "AJM", "UAQ", "RAK", "FUJ"}
STEP = re.compile(r"\*:(\w+)\[namespace-uri\(\)='[^']*'\]\[(\d+)\]")
PLACES = {
	"AccountingSupplierParty": "Seller",
	"AccountingCustomerParty": "Buyer",
	"Delivery": "Delivery",
	"PaymentMeans": "Payment",
	"AllowanceCharge": "Discount or charge",
	"TaxTotal": "VAT",
	"LegalMonetaryTotal": "Totals",
	"BillingReference": "Original invoice",
}


class InMemoryRequest(Request):
	"""Flask puts uploads above 500 kB in a temporary file. The page promises not to."""

	def _get_file_stream(self, *args, **kwargs):
		return io.BytesIO()


app = Flask(__name__)
app.request_class = InMemoryRequest
app.config.update(MAX_CONTENT_LENGTH=MAX_BYTES + 64 * 1024, MAX_FORM_MEMORY_SIZE=MAX_BYTES + 64 * 1024)


def locate(root, location: str) -> tuple[str, int | None]:
	"""Where a finding is: a name people know, and the line in the file."""
	if match := re.fullmatch(r"line (\d+)", location):
		return "", int(match[1])
	steps = STEP.findall(location)[1:]
	node = root
	for name, index in steps:
		found = [child for child in node.iterchildren(f"{{*}}{name}")]
		if len(found) < int(index):
			break
		node = found[int(index) - 1]
	if not steps:
		return "Whole invoice", None
	name, index = steps[0]
	place = f"Line {index}" if name in ("InvoiceLine", "CreditNoteLine") else PLACES.get(name, "")
	return place, node.sourceline


def emirate_findings(root) -> list[Finding]:
	"""The official rule for this (ibr-128-ae) never runs on the seller's and buyer's address."""
	findings = []
	for address in root.iter("{*}PostalAddress"):
		code = (address.findtext("{*}CountrySubentity") or "").strip()
		if address.findtext("{*}Country/{*}IdentificationCode") == "AE" and code and code not in EMIRATES:
			path = "".join(
				f"/*:{etree.QName(node).localname}[namespace-uri()='']"
				f"[{1 + len(list(node.itersiblings(node.tag, preceding=True)))}]"
				for node in [*reversed(list(address.iterancestors())), address]
			)
			findings.append(Finding("emirate-code", "fatal", f'"{code}" is not an emirate code', path))
	return findings


def check(xml: bytes) -> dict:
	report = validate(xml)
	findings = list(report.findings)
	root = invoice = None
	if not any(f.rule_id in ("xml-syntax", "xml-doctype") for f in findings):
		root = etree.fromstring(xml, etree.XMLParser(resolve_entities=False, no_network=True))
		if not any(f.rule_id == "ibr-128-ae" for f in findings):
			findings += emirate_findings(root)
		try:
			invoice = parse(xml)
		except ParseError:
			pass

	problems = {}
	for f in findings:
		place, line = locate(root, f.location) if root is not None else ("", None)
		key = (f.rule_id, f.message)
		problem = problems.setdefault(
			key,
			{
				"rule": f.rule_id,
				"help": explain(f.rule_id, f.message),
				"official": official(f.rule_id, f.message),
				"warning": f.severity not in ("fatal", "error"),
				"own": f.rule_id == "emirate-code",
				"where": [],
			},
		)
		where = ", ".join(filter(None, [place, f"line {line} of the file" if line else ""]))
		if where and where not in problem["where"]:
			problem["where"].append(where)
	problems = sorted(problems.values(), key=lambda p: p["warning"])
	return {
		"passed": not any(not p["warning"] for p in problems),
		"incomplete": any(f.rule_id.startswith(("xml-", "ubl-")) for f in findings),
		"problems": problems[:MAX_SHOWN],
		"more": max(0, len(problems) - MAX_SHOWN),
		"invoice": invoice,
	}


def page(status=200, **context):
	return (
		render_template(
			"page.html",
			contact_url=os.environ.get("CHECKER_CONTACT_URL"),
			contact_label=os.environ.get("CHECKER_CONTACT_LABEL", "Ask for help"),
			**context,
		),
		status,
	)


@app.get("/")
def home():
	return page()


@app.get("/sample/<name>")
def sample(name):
	if name not in SAMPLES:
		abort(404)
	if "download" in request.args:
		return send_from_directory(HERE / "samples", SAMPLES[name], as_attachment=True)
	return page(
		result=check((HERE / "samples" / SAMPLES[name]).read_bytes()), file_name=SAMPLES[name], sample=name
	)


@app.post("/")
def upload():
	file = request.files.get("file")
	content = file.read() if file and file.filename else request.form.get("xml", "").strip().encode()
	if not content:
		return page(400, error="Choose an XML file first, or paste its text.")
	if len(content) > MAX_BYTES:
		return too_large(None)
	return page(result=check(content), file_name=file.filename if file and file.filename else "Pasted text")


@app.errorhandler(413)
def too_large(_error):
	return page(413, error="This file is too large. The limit is 1 MB, which is enough for about 500 lines.")


@app.after_request
def headers(response):
	response.headers["Content-Security-Policy"] = (
		"default-src 'none'; style-src 'self'; script-src 'self'; img-src 'self'; form-action 'self'; "
		"base-uri 'none'; frame-ancestors 'none'"
	)
	response.headers["X-Content-Type-Options"] = "nosniff"
	response.headers["Referrer-Policy"] = "no-referrer"
	if request.method == "POST":
		response.headers["Cache-Control"] = "no-store"
	return response


if __name__ == "__main__":
	from waitress import serve

	serve(app, host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", 8030)), threads=4)
