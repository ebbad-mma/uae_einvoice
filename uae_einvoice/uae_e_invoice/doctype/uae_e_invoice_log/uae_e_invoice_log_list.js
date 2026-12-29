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
			Received: "blue",
			"Needs Review": "orange",
			"Draft Created": "green",
			"Own Copy": "gray",
		}[doc.status];
		return [__(doc.status), color || "gray", `status,=,${doc.status}`];
	},
};
