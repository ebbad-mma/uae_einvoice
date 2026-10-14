frappe.ui.form.on("UAE E-Invoice Settings", {
	onload(frm) {
		frappe
			.call("uae_einvoice.uae_e_invoice.doctype.uae_e_invoice_settings.uae_e_invoice_settings.get_adapter_names")
			.then((r) => frm.set_df_property("asp_adapter", "options", r.message || []));
	},
	setup(frm) {
		const company_filter = (doc, cdt, cdn) => ({ filters: { company: locals[cdt][cdn].company } });
		frm.set_query("account", "vat_accounts", (doc, cdt, cdn) => ({
			filters: { company: locals[cdt][cdn].company, is_group: 0 },
		}));
		frm.set_query("bank_account", "companies", company_filter);
	},
});
