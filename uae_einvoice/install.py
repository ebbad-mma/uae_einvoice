import frappe

from uae_einvoice.uom_codes import STANDARD_UOM_CODES


def seed():
	"""Runs after fixtures are synced, on install (after_sync) and on every migrate."""
	seed_uom_codes()


def seed_uom_codes():
	if not frappe.db.has_column("UOM", "uae_unece_code"):
		return
	existing = frappe.get_all(
		"UOM",
		filters={"name": ["in", list(STANDARD_UOM_CODES)]},
		fields=["name", "uae_unece_code"],
	)
	for row in existing:
		# Only fill empty values; never overwrite a code the user has set.
		if not row.uae_unece_code:
			frappe.db.set_value(
				"UOM", row.name, "uae_unece_code", STANDARD_UOM_CODES[row.name], update_modified=False
			)
