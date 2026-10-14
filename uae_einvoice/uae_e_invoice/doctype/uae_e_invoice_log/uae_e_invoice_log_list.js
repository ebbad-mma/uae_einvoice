frappe.listview_settings["UAE E-Invoice Log"] = {
	add_fields: ["status", "direction"],
	get_indicator(doc) {
		const color = {
			Queued: "orange",
			Validated: "blue",
			Submitted: "blue",
			Accepted: "green",
			Rejected: "red",
			Failed: "red",
		}[doc.status];
		return [__(doc.status), color || "gray", `status,=,${doc.status}`];
	},
};
