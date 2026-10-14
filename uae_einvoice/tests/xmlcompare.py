"""Compare two UBL documents by content, for golden-file tests.

Ignores comments, whitespace-only text and xsi attributes. Text that parses as a number
is compared as a Decimal, so "1000" equals "1000.00". Returns a list of differences
(empty when equal), each with the path where it occurs.
"""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

from lxml import etree

XSI = "http://www.w3.org/2001/XMLSchema-instance"


def _clean(xml: bytes, drop: tuple[str, ...]) -> etree._Element:
	root = etree.fromstring(xml, etree.XMLParser(remove_comments=True, remove_blank_text=True))
	for path in drop:
		for el in root.xpath(path, namespaces=NS):
			el.getparent().remove(el)
	return root


NS = {
	"cac": "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2",
	"cbc": "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2",
}


_NUMBER = re.compile(r"^-?(0|[1-9]\d*)(\.\d+)?$")


def _value(text: str | None):
	"""Numbers compare as Decimals. Codes with a leading zero ("0235", "00000000") stay text."""
	text = (text or "").strip()
	if _NUMBER.match(text):
		try:
			return Decimal(text)
		except InvalidOperation:
			pass
	return text


def _attrs(el) -> dict:
	return {k: _value(v) for k, v in el.attrib.items() if not k.startswith(f"{{{XSI}}}")}


def _path(el) -> str:
	parts = []
	while el is not None:
		parent = el.getparent()
		name = etree.QName(el).localname
		if parent is not None:
			same = [s for s in parent if etree.QName(s).localname == name]
			if len(same) > 1:
				name += f"[{same.index(el) + 1}]"
		parts.append(name)
		el = parent
	return "/" + "/".join(reversed(parts))


def diff(expected: bytes, actual: bytes, drop_from_expected: tuple[str, ...] = ()) -> list[str]:
	a, b = _clean(expected, drop_from_expected), _clean(actual, ())
	out: list[str] = []

	def walk(x, y):
		if etree.QName(x) != etree.QName(y):
			out.append(f"{_path(x)}: element {etree.QName(x).localname} vs {etree.QName(y).localname}")
			return
		if _value(x.text) != _value(y.text):
			out.append(f"{_path(x)}: text {x.text!r} vs {y.text!r}")
		if _attrs(x) != _attrs(y):
			out.append(f"{_path(x)}: attributes {_attrs(x)} vs {_attrs(y)}")
		xs, ys = list(x), list(y)
		if [etree.QName(c).localname for c in xs] != [etree.QName(c).localname for c in ys]:
			out.append(
				f"{_path(x)}: children {[etree.QName(c).localname for c in xs]} vs {[etree.QName(c).localname for c in ys]}"
			)
			return
		for cx, cy in zip(xs, ys, strict=True):
			walk(cx, cy)

	walk(a, b)
	return out
