// Accept, complete and bill are native workflow actions; only side actions are buttons.

frappe.ui.form.on("Overhaul Order", {
	setup(frm) {
		frm.custom_make_buttons = {
			"Material Request": "Material Request",
			"Stock Entry": "Stock Entry",
			"Sales Invoice": "Sales Invoice",
			"Delivery Note": "Delivery Note",
		};
		overhaul.order_ui.setup_queries(frm);
	},

	onload(frm) {
		overhaul.order_ui.setup_queries(frm);
	},

	refresh(frm) {
		overhaul.order_ui.setup_queries(frm);
		overhaul.order_ui.setup_service_mode_visibility(frm);
		overhaul.order_ui.setup_batch_indicator(frm);
		if (frm.is_new()) return;
		overhaul.order_ui.add_action_buttons(frm);
	},

	before_workflow_action(frm) {
		return overhaul.order_ui.before_workflow_action(frm);
	},

	is_batch(frm) {
		overhaul.order_ui.setup_queries(frm);
		if (!frm.doc.is_batch && frm.doc.batch_units && frm.doc.batch_units.length) {
			frm.clear_table("batch_units");
			frm.refresh_field("batch_units");
		}
	},

	device_already_registered(frm) {
		if (!frm.doc.device_already_registered && frm.doc.customer_device) {
			frm.set_value("customer_device", null);
		}
	},

	customer_device(frm) {
		if (!frm.doc.customer_device) return;
		frappe.db.get_value(
			"Overhaul Customer Device",
			frm.doc.customer_device,
			[
				"brand",
				"device_category",
				"device_type",
				"serial_number",
				"model_name",
				"reported_issue",
			],
			(r) => {
				if (!r) return;
				frm._syncing_device_category = true;
				const updates = [];
				if (r.device_category)
					updates.push(frm.set_value("device_category", r.device_category));
				if (r.device_type) updates.push(frm.set_value("device_type", r.device_type));
				if (r.brand) updates.push(frm.set_value("brand", r.brand));
				if (r.model_name) updates.push(frm.set_value("model", r.model_name));
				if (r.serial_number && !frm.doc.serial_no)
					updates.push(frm.set_value("serial_no", r.serial_number));
				if (r.reported_issue && !frm.doc.issue_description)
					updates.push(frm.set_value("issue_description", r.reported_issue));
				Promise.all(updates).finally(() => {
					frm._syncing_device_category = false;
				});
			}
		);
	},

	device_type(frm) {
		if (!frm.doc.device_type) return;
		if (!frm.doc.device_description) {
			frm.set_value("device_description", frm.doc.device_type);
		}
		overhaul.order_ui.update_service_charge(frm);
		if (!frm.doc.device_category) {
			frappe.call({
				method: "overhaul.overhaul.queries.get_device_category_ancestry",
				args: { device_type: frm.doc.device_type },
				callback(res) {
					if (res && res.message && res.message.device_category) {
						frm._syncing_device_category = true;
						Promise.resolve(
							frm.set_value("device_category", res.message.device_category)
						).finally(() => {
							frm._syncing_device_category = false;
						});
					}
				},
			});
		}
	},

	order_type(frm) {
		overhaul.order_ui.update_service_charge(frm);
	},

	service_mode(frm) {
		overhaul.order_ui.setup_service_mode_visibility(frm);
	},

	validate(frm) {
		if (
			(frm.doc.pickup_from_customer || frm.doc.delivery_to_customer) &&
			!frm.doc.customer_address
		) {
			frappe.throw(
				__("No address is selected. Customer Address is required for Pickup or Delivery.")
			);
		}
	},

	pickup_from_customer(frm) {
		if (frm.doc.pickup_from_customer && !frm.doc.customer_address) {
			frm.set_value("pickup_from_customer", 0);
			frappe.msgprint(
				__(
					"No address is selected. Please select a Customer Address before enabling Pickup."
				)
			);
		}
	},

	delivery_to_customer(frm) {
		if (frm.doc.delivery_to_customer && !frm.doc.customer_address) {
			frm.set_value("delivery_to_customer", 0);
			frappe.msgprint(
				__(
					"No address is selected. Please select a Customer Address before enabling Delivery."
				)
			);
		}
	},

	device_category(frm) {
		if (frm._syncing_device_category) return;
		overhaul.order_ui.sync_device_mismatch(frm.doc.device_category, frm.doc.device_type, () =>
			frm.set_value("device_type", null)
		);
	},

	customer(frm) {
		frm.set_value("customer_address", null);
		frm.set_value("address_display", null);
		overhaul.order_ui.setup_queries(frm);
		if (frm.doc.customer) {
			frappe
				.xcall("frappe.contacts.doctype.address.address.get_default_address", {
					doctype: "Customer",
					name: frm.doc.customer,
				})
				.then((address) => address && frm.set_value("customer_address", address));
		}
	},

	customer_address(frm) {
		if (frm.doc.customer_address) {
			frappe.call({
				method: "frappe.contacts.doctype.address.address.get_address_display",
				args: { address_dict: frm.doc.customer_address },
				callback(r) {
					if (r.message) frm.set_value("address_display", r.message);
				},
			});
		} else {
			frm.set_value("address_display", null);
		}
	},
});

frappe.ui.form.on("Overhaul Batch Unit", {
	form_render(frm, cdt, cdn) {
		overhaul.order_ui.setup_queries(frm);
		if (frm.fields_dict.batch_units?.grid) {
			const row = frm.fields_dict.batch_units.grid.get_row(cdn);
			const dev_field = row?.get_field("customer_device");
			if (dev_field) {
				const cust = frm.doc.customer;
				dev_field.get_query = () => ({
					filters: cust
						? { customer: cust }
						: { customer: "___NO_CUSTOMER_SELECTED___" },
				});
			}
		}
	},

	batch_units_add(frm) {
		overhaul.order_ui.setup_queries(frm);
	},

	customer_device(frm, cdt, cdn) {
		const row = locals[cdt][cdn];
		if (!row.customer_device) return;
		frappe.db.get_value(
			"Overhaul Customer Device",
			row.customer_device,
			[
				"brand",
				"device_category",
				"device_type",
				"serial_number",
				"model_name",
				"reported_issue",
			],
			(r) => {
				if (!r) return;
				row.__syncing_device_category = true;
				const updates = [];
				if (r.device_category)
					updates.push(
						frappe.model.set_value(cdt, cdn, "device_category", r.device_category)
					);
				if (r.device_type)
					updates.push(frappe.model.set_value(cdt, cdn, "device_type", r.device_type));
				if (r.brand) updates.push(frappe.model.set_value(cdt, cdn, "brand", r.brand));
				if (r.model_name)
					updates.push(frappe.model.set_value(cdt, cdn, "model", r.model_name));
				if (r.serial_number && !row.serial_no)
					updates.push(frappe.model.set_value(cdt, cdn, "serial_no", r.serial_number));
				if (r.reported_issue && !row.issue_description)
					updates.push(
						frappe.model.set_value(cdt, cdn, "issue_description", r.reported_issue)
					);
				Promise.all(updates).finally(() => {
					row.__syncing_device_category = false;
				});
			}
		);
	},

	device_type(frm, cdt, cdn) {
		const row = locals[cdt][cdn];
		if (row.device_type && !row.device_category) {
			frappe.call({
				method: "overhaul.overhaul.queries.get_device_category_ancestry",
				args: { device_type: row.device_type },
				callback(res) {
					if (res && res.message && res.message.device_category) {
						row.__syncing_device_category = true;
						Promise.resolve(
							frappe.model.set_value(
								cdt,
								cdn,
								"device_category",
								res.message.device_category
							)
						).finally(() => {
							row.__syncing_device_category = false;
						});
					}
				},
			});
		}
	},

	device_category(frm, cdt, cdn) {
		const row = locals[cdt][cdn];
		if (row.__syncing_device_category) return;
		overhaul.order_ui.sync_device_mismatch(row.device_category, row.device_type, () =>
			frappe.model.set_value(cdt, cdn, "device_type", null)
		);
	},
});
