// UAE e-invoice status, buttons and XML viewer on the Sales Invoice form.

frappe.provide("uae_einvoice");

uae_einvoice.STATUS_COLOR = {
	Queued: "orange",
	Validated: "blue",
	Submitted: "blue",
	Accepted: "green",
	Rejected: "red",
	Failed: "red",
	"Not Applicable": "gray",
};

uae_einvoice.TYPE_LABEL = {
	380: __("Tax invoice"),
	480: __("Commercial invoice"),
	381: __("Tax credit note"),
	81: __("Commercial credit note"),
};

uae_einvoice.API = "uae_einvoice.einvoice.api";

frappe.ui.form.on("Sales Invoice", {
	setup(frm) {
		// The background job publishes this when the status changes.
		frappe.realtime.on("uae_einvoice_status", (data) => {
			if (data.sales_invoice === frm.doc.name && !frm.is_dirty()) {
				frm.reload_doc();
			}
		});
	},

	refresh(frm) {
		if (frm.doc.docstatus !== 1 && !frm.doc.uae_einvoice_log) return;
		frappe
			.call(`${uae_einvoice.API}.get_status`, { sales_invoice: frm.doc.name })
			.then((r) => r.message && uae_einvoice.render(frm, r.message));
	},
});

uae_einvoice.render = function (frm, info) {
	const group = __("E-Invoice");

	if (info.status) {
		const color = uae_einvoice.STATUS_COLOR[info.status] || "gray";
		const parts = [`<span class="indicator-pill ${color}">${__(info.status)}</span>`];
		if (info.type_code) {
			const label = uae_einvoice.TYPE_LABEL[info.type_code] || "";
			parts.push(`${info.type_code} ${label}`.trim());
		}
		if (info.status === "Queued" && info.retry_count) {
			parts.push(
				__("retry {0} at {1}", [info.retry_count, frappe.datetime.str_to_user(info.next_retry_at)])
			);
		}
		if (info.asp_reference) parts.push(__("ASP ref {0}", [frappe.utils.escape_html(info.asp_reference)]));

		let html = `<div>${__("UAE e-invoice")}: ${parts.join(" &middot; ")}</div>`;
		const problem = ["Failed", "Rejected"].includes(info.status) || info.retry_count;
		if (problem && info.error_message) {
			html += `<div class="text-muted small" style="white-space: pre-wrap; margin-top: 4px">${frappe.utils.escape_html(info.error_message)}</div>`;
		}
		frm.dashboard.set_headline_alert(html);
	}

	if (info.has_xml) {
		frm.add_custom_button(__("Print e-invoice"), () => uae_einvoice.print_einvoice(info.log), group);
		frm.add_custom_button(__("View e-invoice XML"), () => uae_einvoice.show_xml({ sales_invoice: frm.doc.name }), group);
	}
	if (info.can_resend) {
		frm.add_custom_button(__("Resend"), () => uae_einvoice.resend(frm), group);
	}
	if (info.can_send) {
		frm.add_custom_button(__("Send e-invoice"), () => uae_einvoice.resend(frm), group);
	}
	if (info.log) {
		frm.add_custom_button(__("Open Log"), () => frappe.set_route("Form", "UAE E-Invoice Log", info.log), group);
	}
};

uae_einvoice.resend = function (frm) {
	frappe.confirm(__("Queue this e-invoice to be sent to the ASP again?"), () =>
		frappe
			.call({
				method: `${uae_einvoice.API}.resend`,
				args: { sales_invoice: frm.doc.name },
				freeze: true,
				freeze_message: __("Queueing..."),
			})
			.then(() => {
				frappe.show_alert({ message: __("E-invoice queued"), indicator: "green" });
				frm.reload_doc();
			})
	);
};

uae_einvoice.show_xml = function (args) {
	frappe.call(`${uae_einvoice.API}.get_xml`, args).then((r) => {
		const data = r.message;
		const validation = data.validation || {};
		const errors = (validation.findings || []).filter((f) => ["fatal", "error"].includes(f.severity));
		const summary = validation.passed
			? `<p class="text-success">${__("Passed UBL 2.1 schema and PINT AE validation.")}</p>`
			: `<p class="text-danger">${__("Validation failed:")}</p><ul>${errors
					.map((f) => `<li><b>${frappe.utils.escape_html(f.rule_id)}</b> ${frappe.utils.escape_html(f.message)}</li>`)
					.join("")}</ul>`;

		const dialog = new frappe.ui.Dialog({
			title: data.file_name,
			size: "extra-large",
			fields: [{ fieldtype: "HTML", fieldname: "body" }],
			primary_action_label: __("Download"),
			primary_action() {
				window.open(data.file_url);
			},
		});
		dialog.fields_dict.body.$wrapper.html(
			`${summary}<pre style="max-height: 60vh; overflow: auto; font-size: 12px">${frappe.utils.escape_html(data.xml)}</pre>`
		);
		dialog.show();
	});
};

// The readable e-invoice, rendered from the stored XML (print format on the log).
uae_einvoice.print_einvoice = function (log) {
	const params = new URLSearchParams({
		doctype: "UAE E-Invoice Log",
		name: log,
		format: "UAE E-Invoice",
		no_letterhead: 1,
	});
	window.open(frappe.urllib.get_full_url(`/printview?${params}`));
};
