"""One-click VAT setup, and which templates the readiness report mentions."""

import frappe

from uae_einvoice.compat import get_test_case_class
from uae_einvoice.einvoice import readiness, vat_setup
from uae_einvoice.tests import world as w

ITEM_TEMPLATE, SALES_TEMPLATE = "Item Tax Template", "Sales Taxes and Charges Template"


class TestVatSetup(get_test_case_class()):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		w.setup_world()

	def setUp(self):
		super().setUp()
		frappe.db.savepoint("vat_setup_test")

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback(save_point="vat_setup_test")
		frappe.clear_document_cache(vat_setup.SETTINGS, vat_setup.SETTINGS)
		super().tearDown()

	def forget_templates(self):
		"""As on a new company: ERPNext's templates only."""
		frappe.db.set_value(ITEM_TEMPLATE, {"company": w.COMPANY}, "uae_vat_category", None)
		frappe.db.set_value(SALES_TEMPLATE, {"company": w.COMPANY}, "uae_default_vat_category", None)
		frappe.db.delete("UAE E-Invoice VAT Account", {"company": w.COMPANY})
		frappe.clear_document_cache(vat_setup.SETTINGS, vat_setup.SETTINGS)

	def test_creates_working_templates_once(self):
		self.forget_templates()
		self.assertEqual(vat_setup.suggest_vat_account(w.COMPANY), w.VAT_ACCOUNT)
		result = vat_setup.setup_vat(w.COMPANY, w.VAT_ACCOUNT, "DL8.46.1", 1)
		self.assertEqual(set(result["item_tax_templates"]), {"S", "Z", "O", "AE", "E"})
		rates = {
			code: frappe.db.get_value("Item Tax Template Detail", {"parent": name}, "tax_rate")
			for code, name in result["item_tax_templates"].items()
		}
		self.assertEqual(rates, {"S": 5, "Z": 0, "O": 0, "AE": 0, "E": 0})
		self.assertEqual(
			frappe.get_all(SALES_TEMPLATE, {"company": w.COMPANY, "is_default": 1}, pluck="name"),
			[result["sales_template"]],
		)
		self.assertIn(w.VAT_ACCOUNT, frappe.get_doc(vat_setup.SETTINGS).get_vat_accounts(w.COMPANY))
		self.assertEqual(vat_setup.setup_vat(w.COMPANY, w.VAT_ACCOUNT, "DL8.46.1", 1), result)

	def test_reuses_templates_made_by_hand(self):
		before = {dt: set(frappe.get_all(dt, pluck="name")) for dt in (ITEM_TEMPLATE, SALES_TEMPLATE)}
		result = vat_setup.setup_vat(w.COMPANY, w.VAT_ACCOUNT)
		self.assertLessEqual(set(result["item_tax_templates"].values()), before[ITEM_TEMPLATE])
		self.assertIn(result["sales_template"], before[SALES_TEMPLATE])

	def test_changed_template_is_not_overwritten(self):
		self.forget_templates()
		first = vat_setup.setup_vat(w.COMPANY, w.VAT_ACCOUNT)["item_tax_templates"]["S"]
		frappe.db.set_value("Item Tax Template Detail", {"parent": first}, "tax_rate", 7)
		second = vat_setup.setup_vat(w.COMPANY, w.VAT_ACCOUNT)["item_tax_templates"]["S"]
		self.assertNotEqual(first, second)
		self.assertEqual(frappe.db.get_value("Item Tax Template Detail", {"parent": first}, "tax_rate"), 7)

	def test_refuses_wrong_account_and_user(self):
		income = frappe.db.get_value("Account", {"company": w.COMPANY, "root_type": "Income", "is_group": 0})
		self.assertRaises(frappe.ValidationError, vat_setup.setup_vat, w.COMPANY, income)
		frappe.set_user("Guest")
		self.assertRaises(frappe.PermissionError, vat_setup.setup_vat, w.COMPANY, w.VAT_ACCOUNT)

	def test_readiness_ignores_unused_templates(self):
		self.forget_templates()
		frappe.db.set_value(SALES_TEMPLATE, {"company": w.COMPANY}, "is_default", 0)
		w.make_invoice(w.CUSTOMER_ONBOARDED, [(w.ITEM_SERVICE, 1, 100)])
		found = readiness.check(w.COMPANY, invoices=0)
		records = {f["record"] for f in found if f["doctype"] in (ITEM_TEMPLATE, SALES_TEMPLATE)}
		self.assertIn(w.TEMPLATE["S"], records)
		self.assertIn(w.TAXES_TEMPLATE, records)
		self.assertNotIn(f"UAE Excise 100% - {w.ABBR}", records)
		self.assertTrue([f for f in found if "Set Up VAT" in f["problem"]])

	def test_uninstall_restores_negative_rate_check(self):
		from uae_einvoice.install import before_uninstall

		frappe.db.set_single_value("Selling Settings", "allow_negative_rates_for_items", 1)
		frappe.db.set_single_value(vat_setup.SETTINGS, "restrict_negative_rates", 1)
		before_uninstall()
		self.assertFalse(frappe.db.get_single_value("Selling Settings", "allow_negative_rates_for_items"))
		self.assertFalse(frappe.db.exists("Scheduled Job Type", {"method": ["like", "uae_einvoice.%"]}))
