frappe.ui.form.on("Overhaul Customer Device", {
	setup(frm) {
		frm.set_query("device_category", () => ({
			query: "overhaul.overhaul.queries.device_category_query",
			filters: { top_level_only: 1 },
		}));
		frm.set_query("device_type", () => ({
			query: "overhaul.overhaul.queries.device_query",
			filters: {
				device_category: frm.doc.device_category || undefined,
			},
		}));
	},
	device_type(frm) {
		if (frm.doc.device_type && !frm.doc.device_category) {
			frappe.call({
				method: "overhaul.overhaul.queries.get_device_category_ancestry",
				args: { device_type: frm.doc.device_type },
				callback(res) {
					if (res && res.message && res.message.device_category) {
						frm.set_value("device_category", res.message.device_category);
					}
				},
			});
		}
	},
	refresh(frm) {
		if (!frm.is_new()) {
			frm.add_custom_button(__("Book On-Site Service"), () => {
				frappe.confirm(__("Create an On-Site Overhaul Order for this device?"), () => {
					frappe.call({
						method: "overhaul.overhaul.follow_ups.book_on_site_service",
						args: { device_name: frm.doc.name },
						freeze: true,
						freeze_message: __("Booking service order..."),
						callback(r) {
							if (r.message && r.message.order_name) {
								frappe.show_alert({
									message: __("Created Overhaul Order {0}", [
										r.message.order_name,
									]),
									indicator: "green",
								});
								frappe.set_route("Form", "Overhaul Order", r.message.order_name);
							}
						},
					});
				});
			}).addClass("btn-primary");
		}
	},
});
