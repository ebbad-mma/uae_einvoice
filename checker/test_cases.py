"""Writes invoices and what the ERPNext app's validation says about each, as JSON, for test.mjs."""

import base64
import json
import re
import sys
from pathlib import Path

from lxml import etree

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parent))


def documents():
	yield (HERE / "src/samples/correct.xml").read_bytes(), 1
	yield (HERE / "src/samples/with_mistakes.xml").read_bytes(), 0
	for path in sorted((HERE.parent / "uae_einvoice/tests/golden").glob("*.xml")):
		text = path.read_text(encoding="utf-8")
		text = text.replace("{UUID}", "6f1c1d3e-9a55-4c0e-8a0f-2f6f0a4b7c11")
		text = re.sub(r"\{\w*DATE\w*\}", "2027-07-01", text)
		yield re.sub(r"\{[A-Z_]+\}", "X1", text).encode(), 9


def variants(xml, step):
	"""Take an element out, or change its text."""
	yield xml
	for index in range(1, len(list(etree.fromstring(xml).iter())) if step else 0, step or 1):
		for change in ("remove", "text"):
			root = etree.fromstring(xml)
			node = list(root.iter())[index]
			if change == "remove":
				node.getparent().remove(node)
			elif len(node) == 0:
				node.text = "7" if (node.text or "").replace(".", "").isdigit() else "zz"
			else:
				continue
			yield etree.tostring(root)


def main():
	from uae_einvoice.einvoice.validation import validate

	correct = (HERE / "src/samples/correct.xml").read_text()
	special = [
		correct.encode("utf-8-sig"),
		('<?xml version="1.0" encoding="UTF-16"?>' + correct).encode("utf-16"),
		('<?xml version="1.0" encoding="ISO-8859-1"?>' + correct.replace("Buyer", "Café")).encode("latin-1"),
		b'<!DOCTYPE Invoice SYSTEM "http://127.0.0.1:9/x.dtd">' + correct.encode(),
		b"%PDF-1.4",
		b"<html/>",
	]
	xmls = special + [v for xml, step in documents() for v in variants(xml, step)]
	cases = []
	for xml in xmls:
		found = {f"{f.rule_id}|{f.severity in ('fatal', 'error')}" for f in validate(xml).findings}
		cases.append({"xml": base64.b64encode(xml).decode(), "rules": sorted(found)})
	json.dump(cases, sys.stdout)


main()
