// Review notes for Purchase Invoices created from received UAE e-invoices.

frappe.ui.form.on("Purchase Invoice", {
	refresh(frm) {
		if (!frm.doc.uae_einvoice_log) return;
		const notes = frm.doc.uae_einvoice_review;
		const html = notes
			? `<div><b>${__("Created from a received e-invoice. Check before submitting:")}</b></div>
			   <div style="white-space: pre-wrap; margin-top: 4px">${frappe.utils.escape_html(notes)}</div>`
			: `<div>${__("Created from a received e-invoice; everything was matched. Review and submit.")}</div>`;
		if (frm.doc.docstatus === 0) frm.dashboard.set_headline_alert(html, notes ? "orange" : "blue");
		frm.add_custom_button(__("E-Invoice Log"), () =>
			frappe.set_route("Form", "UAE E-Invoice Log", frm.doc.uae_einvoice_log)
		);
		// The supplier's e-invoice as received, to compare with this draft.
		frm.add_custom_button(__("Print received e-invoice"), () => {
			const params = new URLSearchParams({
				doctype: "UAE E-Invoice Log",
				name: frm.doc.uae_einvoice_log,
				format: "UAE E-Invoice",
				no_letterhead: 1,
			});
			window.open(frappe.urllib.get_full_url(`/printview?${params}`));
		});
	},
});
