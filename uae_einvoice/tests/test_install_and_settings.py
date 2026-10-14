"""Integration tests: need a site with erpnext and uae_einvoice installed."""

import json
from pathlib import Path

import frappe

from uae_einvoice.asp.base import Environment
from uae_einvoice.asp.mock import MockASPAdapter
from uae_einvoice.asp.registry import available_adapters, build_config, get_adapter
from uae_einvoice.compat import get_test_case_class
from uae_einvoice.uom_codes import STANDARD_UOM_CODES

TestCase = get_test_case_class()
SETTINGS = "UAE E-Invoice Settings"
FIXTURES = Path(__file__).parent.parent / "fixtures" / "custom_field.json"


class TestInstall(TestCase):
	def test_every_custom_field_exists(self):
		for field in json.loads(FIXTURES.read_text()):
			self.assertTrue(
				frappe.get_meta(field["dt"]).has_field(field["fieldname"]),
				f"{field['dt']}.{field['fieldname']} missing",
			)

	def test_role_exists(self):
		self.assertTrue(frappe.db.exists("Role", "E-Invoice Manager"))

	def ensure_uom(self, name, code=None):
		if frappe.db.exists("UOM", name):
			frappe.delete_doc("UOM", name, force=True)
		return frappe.get_doc({"doctype": "UOM", "uom_name": name, "uae_unece_code": code}).insert()

	def test_new_standard_uom_gets_code(self):
		"""Covers UOMs created later, e.g. by ERPNext's setup wizard."""
		self.assertEqual(self.ensure_uom("Box").uae_unece_code, "XBX")

	def test_explicit_code_kept_on_insert(self):
		self.assertEqual(self.ensure_uom("Box", "XBX").uae_unece_code, "XBX")
		self.assertEqual(self.ensure_uom("Nos", "C62").uae_unece_code, "C62")

	def test_seed_fills_empty_and_keeps_user_value(self):
		from uae_einvoice.install import seed_uom_codes

		self.ensure_uom("Box")
		frappe.db.set_value("UOM", "Box", "uae_unece_code", None)
		self.ensure_uom("Nos", "C62")
		seed_uom_codes()
		self.assertEqual(frappe.db.get_value("UOM", "Box", "uae_unece_code"), "XBX")
		self.assertEqual(frappe.db.get_value("UOM", "Nos", "uae_unece_code"), "C62")

	def test_unknown_uom_gets_no_code(self):
		self.assertFalse(self.ensure_uom("_Test UAE Odd Unit").uae_unece_code)

	def test_settings_permissions(self):
		roles = {p.role for p in frappe.get_meta(SETTINGS).permissions if p.write}
		self.assertEqual(roles, {"System Manager", "Accounts Manager", "E-Invoice Manager"})


class TestSettings(TestCase):
	def settings(self, **values):
		doc = frappe.get_single(SETTINGS)
		doc.update({"enabled": 0, "asp_adapter": "Mock", "adapter_options": None, "companies": [], **values})
		return doc

	def test_mock_adapter_registered(self):
		self.assertIn("Mock", available_adapters())

	def test_unknown_adapter_rejected(self):
		with self.assertRaises(frappe.ValidationError):
			self.settings(asp_adapter="Nope").save()

	def test_credentials_in_options_rejected(self):
		with self.assertRaises(frappe.ValidationError):
			self.settings(adapter_options=json.dumps({"api_token": "x"})).save()

	def test_enable_needs_a_company(self):
		with self.assertRaises(frappe.ValidationError):
			self.settings(enabled=1).save()

	def test_password_fields_are_encrypted_and_hidden(self):
		doc = self.settings(client_secret="top-secret-value")
		doc.save()
		stored = frappe.db.get_single_value(SETTINGS, "client_secret")
		self.assertNotEqual(stored, "top-secret-value")  # only a mask is stored on the doc
		config = build_config(frappe.get_single(SETTINGS))
		self.assertEqual(config.client_secret, "top-secret-value")
		self.assertNotIn("top-secret-value", repr(config))

	def test_get_adapter_builds_mock_with_scenario(self):
		doc = self.settings(mock_scenario="Delayed Accept", environment="Sandbox")
		doc.save()
		adapter = get_adapter(frappe.get_single(SETTINGS))
		self.assertIsInstance(adapter, MockASPAdapter)
		self.assertEqual(adapter.config.options["scenario"], "delayed_accept")
		self.assertEqual(adapter.config.environment, Environment.SANDBOX)
