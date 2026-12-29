import json

import frappe
from frappe import _
from frappe.model.document import Document

from uae_einvoice.asp.registry import available_adapters

# Keys that must never be stored in the plain-text adapter options.
SECRET_HINTS = ("secret", "password", "token", "key", "credential", "auth")


class UAEEInvoiceSettings(Document):
	def validate(self):
		self.validate_adapter()
		self.validate_adapter_options()
		self.validate_webhook_token()
		self.validate_companies()
		self.validate_vat_accounts()
		self.validate_retry_policy()
		if self.enabled and not any(row.enabled for row in self.companies):
			frappe.throw(_("Add at least one enabled company before enabling e-invoicing."))
		if self.enabled and frappe.db.get_single_value("Accounts Settings", "round_row_wise_tax"):
			frappe.msgprint(
				_(
					"Accounts Settings has Round Tax Amount Row-wise enabled. ERPNext then rounds VAT per line, "
					"which can exceed the 0.02 difference PINT AE allows and block e-invoices. Disable it "
					"unless you need it."
				),
				indicator="orange",
				title=_("Tax rounding"),
			)

	def validate_adapter(self):
		if self.asp_adapter not in available_adapters():
			frappe.throw(
				_("ASP adapter {0} is not installed. Available: {1}").format(
					frappe.bold(self.asp_adapter), ", ".join(sorted(available_adapters()))
				)
			)

	def validate_adapter_options(self):
		if not self.adapter_options:
			return
		try:
			options = json.loads(self.adapter_options)
		except ValueError:
			frappe.throw(_("Adapter Options must be valid JSON."))
		if not isinstance(options, dict):
			frappe.throw(_("Adapter Options must be a JSON object."))
		leaked = [k for k in options if any(hint in k.lower() for hint in SECRET_HINTS)]
		if leaked:
			frappe.throw(
				_(
					"Adapter Options look like they contain credentials ({0}). Use the password fields instead."
				).format(", ".join(leaked))
			)

	def validate_webhook_token(self):
		# An unchanged password field holds only asterisks here.
		token = self.webhook_token or ""
		if token.strip("*") and len(token) < 20:
			frappe.throw(_("Webhook Token must have at least 20 characters."))

	def validate_companies(self):
		seen = set()
		for row in self.companies:
			if row.company in seen:
				frappe.throw(
					_("Row {0}: company {1} is listed twice.").format(row.idx, frappe.bold(row.company))
				)
			seen.add(row.company)

			currency = frappe.get_cached_value("Company", row.company, "default_currency")
			if currency != "AED":
				frappe.throw(
					_("Row {0}: {1} has default currency {2}. Only AED companies are supported.").format(
						row.idx, frappe.bold(row.company), currency
					)
				)
			if row.default_payment_means_code == "30" and not row.bank_account:
				frappe.throw(
					_(
						"Row {0}: a Payee Bank Account is required when the payment means is 30 (credit transfer)."
					).format(row.idx)
				)
			if row.advance_account:
				company, root_type, is_group = frappe.db.get_value(
					"Account", row.advance_account, ["company", "root_type", "is_group"]
				)
				if company != row.company or root_type != "Liability" or is_group:
					frappe.throw(
						_("Row {0}: {1} must be a liability account of {2}, and not a group.").format(
							row.idx, frappe.bold(row.advance_account), row.company
						)
					)
			if row.advance_item and frappe.get_cached_value("Item", row.advance_item, "is_stock_item"):
				frappe.throw(_("Row {0}: the Advance Item must not be a stock item.").format(row.idx))
			if row.bank_account:
				bank_company = frappe.db.get_value("Bank Account", row.bank_account, "company")
				if bank_company and bank_company != row.company:
					frappe.throw(_("Row {0}: bank account belongs to {1}.").format(row.idx, bank_company))

	def validate_vat_accounts(self):
		for row in self.vat_accounts:
			account_company = frappe.get_cached_value("Account", row.account, "company")
			if account_company != row.company:
				frappe.throw(
					_("VAT Accounts row {0}: {1} belongs to {2}, not {3}.").format(
						row.idx, frappe.bold(row.account), account_company, row.company
					)
				)

	def validate_retry_policy(self):
		if (self.retry_backoff_factor or 0) < 1:
			frappe.throw(_("Backoff Factor must be at least 1."))

	def get_company_row(self, company):
		return next((row for row in self.companies if row.company == company and row.enabled), None)

	def get_vat_accounts(self, company) -> set[str]:
		return {row.account for row in self.vat_accounts if row.company == company}


@frappe.whitelist()
def get_adapter_names():
	from uae_einvoice.einvoice.api import require_manager

	require_manager()
	return sorted(available_adapters())
