frappe.ui.form.on("UAE E-Invoice Log", {
	refresh(frm) {
		const api = "uae_einvoice.einvoice.api";
		if (frm.doc.xml_file) {
			frm.add_custom_button(__("View XML"), () => {
				frappe.call(`${api}.get_xml`, { log: frm.doc.name }).then((r) => {
					const d = new frappe.ui.Dialog({ title: r.message.file_name, size: "extra-large", fields: [{ fieldtype: "HTML", fieldname: "body" }] });
					d.fields_dict.body.$wrapper.html(`<pre style="max-height: 60vh; overflow: auto; font-size: 12px">${frappe.utils.escape_html(r.message.xml)}</pre>`);
					d.show();
				});
			});
		}
		const is_manager = frappe.user.has_role(["System Manager", "Accounts Manager", "E-Invoice Manager"]);
		if (is_manager && frm.doc.direction === "Outbound" && ["Failed", "Rejected"].includes(frm.doc.status) && frm.doc.reference_name) {
			frm.add_custom_button(__("Resend"), () =>
				frappe.call({ method: `${api}.resend`, args: { sales_invoice: frm.doc.reference_name }, freeze: true }).then(() => frm.reload_doc())
			);
		}
		if (is_manager && frm.doc.direction === "Inbound" && ["Needs Review", "Failed"].includes(frm.doc.status) && !frm.doc.reference_name) {
			frm.add_custom_button(__("Reprocess"), () =>
				frappe.call({ method: `${api}.reprocess_inbound`, args: { log: frm.doc.name }, freeze: true }).then(() => frm.reload_doc())
			);
		}
		if (frm.doc.reference_doctype && frm.doc.reference_name) {
			frm.add_custom_button(__("Open {0}", [__(frm.doc.reference_doctype)]), () =>
				frappe.set_route("Form", frm.doc.reference_doctype, frm.doc.reference_name)
			);
		}
	},
});
