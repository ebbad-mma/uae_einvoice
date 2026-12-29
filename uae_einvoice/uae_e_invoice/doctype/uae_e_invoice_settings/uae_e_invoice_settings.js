frappe.provide("uae_einvoice");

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
		frm.add_custom_button(__("Check Readiness"), () =>
			frappe.set_route("query-report", "UAE E-Invoice Readiness")
		);
		frm.add_custom_button(__("Set Up VAT"), () => {
			if (frm.is_dirty()) return frappe.msgprint(__("Save the settings first."));
			uae_einvoice.setup_vat(frm);
		});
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

// Creates the tax templates of the user guide, section 3, on one VAT account.
uae_einvoice.setup_vat = function (frm) {
	const METHOD = "uae_einvoice.einvoice.vat_setup";
	const suggest = async () => {
		const company = dialog.get_value("company");
		if (!company) return;
		const r = await frappe.call(`${METHOD}.suggest_vat_account`, { company });
		dialog.set_value("vat_account", r.message || "");
	};
	const dialog = new frappe.ui.Dialog({
		title: __("Set Up VAT"),
		fields: [
			{ fieldname: "company", fieldtype: "Link", options: "Company", label: __("Company"), reqd: 1, onchange: suggest },
			{
				fieldname: "vat_account",
				fieldtype: "Link",
				options: "Account",
				label: __("VAT Account"),
				reqd: 1,
				description: __("The account your 5% sales VAT is posted to."),
				get_query: () => ({
					filters: { company: dialog.get_value("company"), is_group: 0, root_type: "Liability" },
				}),
			},
			{
				fieldname: "exemption_reason",
				fieldtype: "Select",
				options: [
					{ value: "", label: "" },
					{ value: "DL8.46.1", label: __("Certain financial services") },
					{ value: "DL8.46.2", label: __("Residential units") },
					{ value: "DL8.46.3", label: __("Bare land") },
					{ value: "DL8.46.4", label: __("Local passenger transport") },
				],
				label: __("VAT Exemption Reason"),
				description: __("Only if you sell VAT-exempt items."),
			},
			{
				fieldname: "make_default",
				fieldtype: "Check",
				default: 1,
				label: __("Use the new sales tax template on new invoices"),
			},
			{
				fieldtype: "HTML",
				options: `<p class="text-muted small">${__(
					"Creates tax templates for standard rated, zero rated, out of scope and reverse charge sales. Your existing templates are not changed. Afterwards, choose the right template on each item."
				)}</p>`,
			},
		],
		primary_action_label: __("Create"),
		async primary_action(values) {
			const r = await frappe.call({ method: `${METHOD}.setup_vat`, args: values, freeze: true });
			dialog.hide();
			frappe.msgprint({
				title: __("VAT is set up"),
				indicator: "green",
				message: [...Object.values(r.message.item_tax_templates), r.message.sales_template]
					.map(frappe.utils.escape_html)
					.join("<br>"),
			});
			frm.reload_doc();
		},
	});
	dialog.show();
	const company = (frm.doc.companies || [])[0]?.company || frappe.defaults.get_user_default("Company");
	if (company) dialog.set_value("company", company);
};
