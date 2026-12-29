frappe.query_reports["UAE E-Invoice Readiness"] = {
	filters: [
		{
			fieldname: "company",
			label: __("Company"),
			fieldtype: "Link",
			options: "Company",
			reqd: 1,
			default: frappe.defaults.get_user_default("Company"),
		},
		{
			fieldname: "months",
			label: __("Customers and Items Used in the Last (Months)"),
			fieldtype: "Int",
			default: 12,
		},
		{
			fieldname: "invoices",
			label: __("Recent Invoices to Try"),
			fieldtype: "Int",
			default: 20,
			description: __("Checked without sending. At most 100."),
		},
	],
	formatter(value, row, column, data, default_formatter) {
		const text = default_formatter(value, row, column, data);
		if (column.fieldname !== "severity" || !data) return text;
		const color = { "Must Fix": "red", Check: "orange", OK: "green" }[data.severity] || "gray";
		return `<span class="indicator-pill ${color}">${__(data.severity)}</span>`;
	},
};
