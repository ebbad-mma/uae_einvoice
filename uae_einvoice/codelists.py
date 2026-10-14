"""PINT AE code lists (genericode files shipped in uae_einvoice/resources/pint_ae).

Codes are normalised to Latin characters on load. The 1.0.4 tax category list spells
"Standard rate additional VAT" with a Greek capital Nu (U+039D), while the Schematron
only accepts a Latin N (docs/spec_conflicts.md, item 4). Any code still containing a
non-ASCII character after normalisation raises, so a new look-alike cannot slip through.

Pure Python, no frappe import.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from functools import cache
from pathlib import Path

CODELIST_DIR = Path(__file__).parent / "resources" / "pint_ae" / "codelist"

# Greek and Cyrillic capitals that render identically to a Latin capital.
_LOOKALIKES = str.maketrans(
	{
		# Greek
		"Α": "A", "Β": "B", "Ε": "E", "Ζ": "Z", "Η": "H", "Ι": "I",
		"Κ": "K", "Μ": "M", "Ν": "N", "Ο": "O", "Ρ": "P", "Τ": "T",
		"Υ": "Y", "Χ": "X",
		# Cyrillic
		"А": "A", "В": "B", "Е": "E", "К": "K", "М": "M", "Н": "H",
		"О": "O", "Р": "P", "С": "C", "Т": "T", "Х": "X",
	}
)  # fmt: skip


class CodeListError(ValueError):
	pass


def normalise_code(code: str) -> str:
	latin = code.strip().translate(_LOOKALIKES)
	if not latin.isascii():
		raise CodeListError(f"Code {code!r} contains non-ASCII characters after normalisation")
	return latin


@cache
def load(name: str) -> dict[str, str]:
	"""Return {code: name} for a code list, e.g. load("Aligned-TaxCategoryCodes")."""
	path = CODELIST_DIR / f"{name}.gc"
	if not path.exists():
		raise CodeListError(f"Unknown code list {name!r}")

	root = ET.parse(path).getroot()
	ns = {"gc": root.tag[1:].split("}")[0]} if root.tag.startswith("{") else {}
	prefix = "gc:" if ns else ""

	codes: dict[str, str] = {}
	for row in root.iterfind(f".//{prefix}Row", ns):
		values = {}
		for value in row.iterfind(f"{prefix}Value", ns):
			simple = value.find(f"{prefix}SimpleValue", ns)
			values[value.get("ColumnRef")] = (simple.text or "").strip() if simple is not None else ""
		code = values.get("id") or values.get("code") or next(iter(values.values()), "")
		if code:
			codes[normalise_code(code)] = values.get("name", "")
	if not codes:
		raise CodeListError(f"Code list {name!r} has no rows")
	return codes


def is_valid(name: str, code: str) -> bool:
	return code in load(name)
