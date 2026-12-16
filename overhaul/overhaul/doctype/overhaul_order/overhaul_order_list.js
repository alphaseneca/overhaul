frappe.listview_settings["Overhaul Order"] = {
	add_fields: [
		"workflow_state",
		"status",
		"order_type",
		"service_mode",
		"priority",
		"accepted_technician",
		"order_id",
		"batch_order_id",
		"unit_number",
		"total_units",
		"customer_name",
	],
	get_indicator: function (doc) {
		const state = doc.workflow_state || doc.status;
		const indicator_map = {
			Draft: ["Draft", "red", "workflow_state,=,Draft"],
			Open: ["Open", "blue", "workflow_state,=,Open"],
			"In Repair": ["In Repair", "orange", "workflow_state,=,In Repair"],
			Repaired: ["Repaired", "green", "workflow_state,=,Repaired"],
			"In Servicing": ["In Servicing", "orange", "workflow_state,=,In Servicing"],
			Serviced: ["Serviced", "green", "workflow_state,=,Serviced"],
			Unrepairable: ["Unrepairable", "red", "workflow_state,=,Unrepairable"],
			Unserviceable: ["Unserviceable", "red", "workflow_state,=,Unserviceable"],
			"Ready to Bill": ["Ready to Bill", "blue", "workflow_state,=,Ready to Bill"],
			"Waiting For Delivery": [
				"Waiting For Delivery",
				"cyan",
				"workflow_state,=,Waiting For Delivery",
			],
			"Sent for Delivery": [
				"Sent for Delivery",
				"purple",
				"workflow_state,=,Sent for Delivery",
			],
			Delivered: ["Delivered", "green", "workflow_state,=,Delivered"],
			Closed: ["Closed", "gray", "workflow_state,=,Closed"],
			Cancelled: ["Cancelled", "red", "workflow_state,=,Cancelled"],
		};
		if (indicator_map[state]) {
			return [__(indicator_map[state][0]), indicator_map[state][1], indicator_map[state][2]];
		}
		return [__(state || "Open"), "blue", "workflow_state,=," + (state || "Open")];
	},
};
