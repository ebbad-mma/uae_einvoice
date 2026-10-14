import frappe

from uae_einvoice.uom_codes import STANDARD_UOM_CODES


def seed(args=None):
	"""Runs after fixtures are synced (after_sync on install, after_migrate), and after the
	setup wizard (setup_wizard_complete, called with the wizard args). ERPNext v15's wizard
	creates UOMs with db_insert, which skips the UOM before_insert hook."""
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


def set_default_uom_code(doc, method=None):
	"""UOM before_insert. ERPNext creates its standard UOMs in the setup wizard, which runs
	after this app is installed, so the install-time seed alone would miss them.
	doc.name is not set yet in before_insert, so match on uom_name."""
	if not doc.get("uae_unece_code") and doc.uom_name in STANDARD_UOM_CODES:
		doc.uae_unece_code = STANDARD_UOM_CODES[doc.uom_name]
