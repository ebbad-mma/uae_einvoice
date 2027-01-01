// UAE e-invoice status, buttons and XML viewer on the Sales Invoice form.

frappe.provide("uae_einvoice");

uae_einvoice.STATUS_COLOR = {
	Queued: "orange",
	Validated: "blue",
	Submitted: "blue",
	Accepted: "green",
	Rejected: "red",
	Failed: "red",
	Cancelled: "gray",
	"Not Applicable": "gray",
};

uae_einvoice.TYPE_LABEL = {
	380: __("Tax invoice"),
	480: __("Commercial invoice"),
	381: __("Tax credit note"),
	81: __("Commercial credit note"),
};

// Same list as OUTCOME_FIELDS in einvoice/jobs.py.
uae_einvoice.OUTCOME_FIELDS = [
	"uae_einvoice_status",
	"uae_einvoice_log",
	"uae_einvoice_uuid",
	"uae_invoice_type_code",
	"uae_invoice_type_reason",
];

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

	onload(frm) {
		// Amend copies these from the cancelled invoice; the server clears them when saving.
		if (frm.is_new() && frm.doc.amended_from) {
			uae_einvoice.OUTCOME_FIELDS.forEach((field) => (frm.doc[field] = null));
		}
	},

	// Most fields are locked after submitting, so problems are shown while they can be fixed.
	// The user decides: e-invoicing never blocks a submission.
	async before_submit(frm) {
		let problems = [];
		try {
			const r = await frappe.call({
				method: `${uae_einvoice.API}.check_before_submit`,
				args: { sales_invoice: frm.doc.name },
				freeze: true,
				freeze_message: __("Checking the e-invoice..."),
			});
			problems = r.message || [];
		} catch (e) {
			return;
		}
		if (!problems.length) return;
		const list = problems.map((p) => `<li>${frappe.utils.escape_html(p)}</li>`).join("");
		await new Promise((resolve) => {
			let submit = false;
			const dialog = new frappe.ui.Dialog({
				title: __("The e-invoice would fail"),
				indicator: "orange",
				fields: [
					{
						fieldtype: "HTML",
						options: `<p>${__("Fix this first. After submitting, you would have to cancel and amend the invoice to change it.")}</p><ul>${list}</ul>`,
					},
				],
				primary_action_label: __("Go Back"),
				primary_action: () => dialog.hide(),
				secondary_action_label: __("Submit Anyway"),
				secondary_action: () => {
					submit = true;
					dialog.hide();
				},
			});
			dialog.onhide = () => {
				if (!submit) frappe.validated = false;
				resolve();
			};
			dialog.show();
		});
	},

	refresh(frm) {
		if (frm.doc.docstatus === 0 && !frm.doc.is_return) {
			frm.add_custom_button(__("Deduct Advance"), () => uae_einvoice.deduct_advance(frm), __("Get Items From"));
		}
		// The form refreshes several times while saving or cancelling: only the last answer counts.
		const request = (frm.uae_status_request = (frm.uae_status_request || 0) + 1);
		if (frm.is_new() || (frm.doc.docstatus !== 1 && !frm.doc.uae_einvoice_log)) return;
		const name = frm.doc.name;
		frappe.call(`${uae_einvoice.API}.get_status`, { sales_invoice: name }).then((r) => {
			if (r.message && request === frm.uae_status_request && name === frm.doc.name) {
				uae_einvoice.render(frm, r.message);
			}
		});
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

		let html = `<div class="uae-einvoice-headline">${__("UAE e-invoice")}: ${parts.join(" &middot; ")}</div>`;
		const problem = ["Failed", "Rejected"].includes(info.status) || info.retry_count;
		const note = info.status === "Submitted" ? info.asp_status_message : problem && info.error_message;
		if (note) {
			html += `<div class="text-muted small" style="white-space: pre-wrap; margin-top: 4px">${frappe.utils.escape_html(note)}</div>`;
		}
		if (info.can_resend) {
			html += `<div class="text-muted small" style="margin-top: 4px">${__(
				"After correcting the setup or a master record, click Resend. To change the invoice itself, cancel and amend it."
			)}</div>`;
		}
		frm.layout.wrapper.find(".uae-einvoice-headline").closest(".form-message").remove();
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

// Customer advances (MoF guidelines, Appendix 5): adds one negative line per advance
// invoice. The e-invoice shows the balance on the items instead of the negative line.
uae_einvoice.deduct_advance = async function (frm) {
	if (!frm.doc.customer || !frm.doc.company) {
		frappe.msgprint(__("Select the customer first."));
		return;
	}
	const items = (frm.doc.items || []).filter((row) => row.item_code);
	const { message: advances } = await frappe.call({
		method: "uae_einvoice.einvoice.advances.get_open_advances",
		args: {
			company: frm.doc.company,
			customer: frm.doc.customer,
			currency: frm.doc.currency,
			exclude: frm.is_new() ? null : frm.doc.name,
			sales_orders: JSON.stringify([...new Set(items.map((row) => row.sales_order).filter(Boolean))]),
		},
		freeze: true,
	});
	const key = (row) => `${row.advance_invoice || row.uae_advance_invoice}::${row.item_tax_template || ""}`;
	const used = new Set(items.filter((row) => row.uae_advance_invoice).map(key));
	const open = (advances || []).filter((row) => !used.has(key(row)));
	if (!open.length) {
		frappe.msgprint(__("This customer has no advance invoices in {0} left to deduct.", [frm.doc.currency]));
		return;
	}

	// Never suggest more than the items with the same VAT treatment are worth.
	const room = {};
	items.forEach((row) => {
		const template = row.item_tax_template || "";
		room[template] = (room[template] || 0) + flt(row.net_amount || row.amount);
	});
	open.forEach((row) => {
		const template = row.item_tax_template || "";
		row.deduct = Math.max(0, Math.min(row.available, flt(room[template])));
		room[template] = flt(room[template]) - row.deduct;
	});

	const dialog = new frappe.ui.Dialog({
		title: __("Deduct Advance"),
		size: "large",
		fields: [
			{
				fieldname: "help",
				fieldtype: "HTML",
				options: `<p class="text-muted">${__(
					"Amounts are before VAT. An advance can only be deducted from items with the same VAT treatment. Tick rows to deduct only those; without a tick, all are deducted."
				)}</p>`,
			},
			{
				fieldname: "advances",
				fieldtype: "Table",
				cannot_add_rows: true,
				cannot_delete_rows: true,
				in_place_edit: true,
				data: open,
				fields: [
					{ fieldname: "advance_invoice", fieldtype: "Link", options: "Sales Invoice", label: __("Advance Invoice"), in_list_view: 1, read_only: 1, columns: 3 },
					{ fieldname: "posting_date", fieldtype: "Date", label: __("Date"), in_list_view: 1, read_only: 1, columns: 2 },
					{ fieldname: "item_tax_template", fieldtype: "Data", label: __("VAT"), in_list_view: 1, read_only: 1, columns: 2 },
					{ fieldname: "available", fieldtype: "Float", precision: 2, label: __("Left"), in_list_view: 1, read_only: 1, columns: 1 },
					{ fieldname: "deduct", fieldtype: "Float", precision: 2, label: __("Deduct"), in_list_view: 1, columns: 2 },
				],
			},
		],
		primary_action_label: __("Deduct"),
		primary_action() {
			// Rows need no tick, but when some are ticked only those are meant.
			const rows = dialog.fields_dict.advances.df.data;
			const ticked = rows.filter((row) => row.__checked);
			const chosen = (ticked.length ? ticked : rows).filter((row) => flt(row.deduct) > 0);
			const wrong = chosen.find((row) => flt(row.deduct, 2) > flt(row.available, 2));
			if (wrong) {
				frappe.msgprint(__("Only {0} is left on {1}.", [format_number(wrong.available), wrong.advance_invoice]));
				return;
			}
			dialog.hide();
			chosen.forEach((row) => uae_einvoice.add_deduction(frm, row));
			frm.refresh_field("items");
			frm.cscript.calculate_taxes_and_totals();
			frm.dirty();
		},
	});
	dialog.show();
};

// Values are set directly: selecting the item would fetch its price and overwrite the rate.
uae_einvoice.add_deduction = function (frm, row) {
	// Prices including VAT: the deduction too, so that ERPNext arrives at the amount before VAT.
	const own_rates = JSON.parse(row.item_tax_rate || "{}");
	const included = (frm.doc.taxes || [])
		.filter((tax) => cint(tax.included_in_print_rate))
		.reduce((sum, tax) => sum + flt(own_rates[tax.account_head] ?? tax.rate), 0);
	const rate = -flt(flt(row.deduct, 2) * (1 + included / 100), 2);
	Object.assign(frm.add_child("items"), {
		item_code: row.item_code,
		item_name: row.item_name,
		description: __("Less: advance invoice {0}", [row.advance_invoice]),
		uom: row.uom,
		stock_uom: row.uom,
		conversion_factor: 1,
		qty: 1,
		stock_qty: 1,
		price_list_rate: 0,
		rate: rate,
		amount: rate,
		income_account: row.income_account,
		cost_center: row.cost_center,
		item_tax_template: row.item_tax_template,
		item_tax_rate: row.item_tax_rate || "{}",
		uae_advance_invoice: row.advance_invoice,
	});
};
