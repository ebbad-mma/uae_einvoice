// Advance invoice for part of a Sales Order (MoF guidelines, Appendix 5).

frappe.ui.form.on("Sales Order", {
	refresh(frm) {
		if (frm.doc.docstatus !== 1 || ["Closed", "Completed"].includes(frm.doc.status)) return;
		if (!frappe.model.can_create("Sales Invoice")) return;
		frm.add_custom_button(
			__("Advance Invoice"),
			() =>
				frappe.prompt(
					{
						fieldname: "percent",
						fieldtype: "Percent",
						label: __("Advance (% of the order, before VAT)"),
						reqd: 1,
						default: 30,
					},
					({ percent }) =>
						frappe
							.call({
								method: "uae_einvoice.einvoice.advances.make_advance_invoice",
								args: { sales_order: frm.doc.name, percent },
								freeze: true,
							})
							.then((r) => {
								const [invoice] = frappe.model.sync(r.message);
								frappe.set_route("Form", invoice.doctype, invoice.name);
							}),
					__("Advance Invoice")
				),
			__("Create")
		);
	},
});
