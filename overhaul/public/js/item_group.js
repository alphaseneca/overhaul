// A device's repair and service Items are Items of that device group (Oven: Oven Repair, Oven Servicing).
frappe.ui.form.on("Item Group", {
	setup(frm) {
		for (const field of ["overhaul_repair_item", "overhaul_service_item"]) {
			frm.set_query(field, () => ({ filters: { item_group: frm.doc.name, disabled: 0 } }));
		}
	},
});
