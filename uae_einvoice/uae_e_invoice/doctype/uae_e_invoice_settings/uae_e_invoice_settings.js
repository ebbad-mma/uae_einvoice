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
		frm.set_query("advance_account", "companies", (doc, cdt, cdn) => ({
			filters: { company: locals[cdt][cdn].company, root_type: "Liability", is_group: 0 },
		}));
		frm.set_query("advance_item", "companies", () => ({ filters: { is_stock_item: 0, is_sales_item: 1 } }));
	},
	refresh(frm) {
		const missing = (frm.doc.companies || []).filter((r) => !r.advance_item || !r.advance_account);
		if (!missing.length || frm.is_new()) return;
		frm.add_custom_button(__("Set Up Customer Advances"), () => {
			if (frm.is_dirty()) return frappe.msgprint(__("Save the settings first."));
			frappe.confirm(
				__(
					"This creates an Advance Payment item and a Customer Advances account for {0}, and lets ERPNext accept negative rates on advance deductions only. Continue?",
					[missing.map((r) => frappe.utils.escape_html(r.company)).join(", ")]
				),
				async () => {
					for (const row of missing) {
						await frappe.call({
							method: "uae_einvoice.einvoice.advances.setup_advances",
							args: { company: row.company },
							freeze: true,
						});
					}
					frappe.show_alert({ message: __("Customer advances are ready"), indicator: "green" });
					frm.reload_doc();
				}
			);
		});
	},
});
