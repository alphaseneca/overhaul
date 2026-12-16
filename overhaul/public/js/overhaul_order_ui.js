// UI helpers for Overhaul Order form, action buttons, dialogs, and link queries.
frappe.provide("overhaul.order_ui");

const ACTIVE_WORK_STATES = ["In Repair", "In Servicing"];
const BILLABLE_STATES = [
	"Ready to Bill",
	"Waiting For Delivery",
	"Sent for Delivery",
	"Delivered",
];
const DELIVERABLE_STATES = ["Ready to Bill", "Waiting For Delivery"];

function call_and_open(method, args, doctype, frm) {
	frappe.call({
		method,
		args,
		freeze: true,
		callback({ message }) {
			frm.reload_doc();
			if (!message) return;
			// Technicians raise Material Requests they cannot open; they stay on the order.
			if (frappe.model.can_read(doctype)) {
				frappe.set_route("Form", doctype, message);
			} else {
				frappe.show_alert({
					message: __("{0} {1} created", [__(doctype), message]),
					indicator: "green",
				});
			}
		},
	});
}

function show_end_work_dialog(frm) {
	const d = new frappe.ui.Dialog({
		title: __("End Work"),
		fields: [
			{
				fieldname: "work_description",
				fieldtype: "Small Text",
				label: __("Work Done"),
				reqd: 1,
			},
		],
		primary_action_label: __("End Work"),
		primary_action(values) {
			frappe.call({
				method: "overhaul.overhaul.work_log.end_work_log",
				args: {
					overhaul_order: frm.doc.name,
					work_description: values.work_description,
				},
				freeze: true,
				callback() {
					d.hide();
					frm.reload_doc();
				},
			});
		},
	});
	d.show();
}

function show_release_dialog(frm) {
	const d = new frappe.ui.Dialog({
		title: __("Release Order"),
		fields: [
			{
				fieldname: "release_reason",
				fieldtype: "Select",
				label: __("Reason"),
				options: [
					"Wrong Assignment",
					"Parts Not Available",
					"Needs Senior Technician",
					"Customer Request",
					"Other",
				].join("\n"),
				reqd: 1,
			},
			{ fieldname: "release_notes", fieldtype: "Small Text", label: __("Notes") },
		],
		primary_action_label: __("Release"),
		primary_action(values) {
			if (values.release_reason === "Other" && !values.release_notes) {
				frappe.msgprint(__("Add notes when the reason is Other."));
				return;
			}
			frappe.call({
				method: "overhaul.overhaul.assignment.release_order",
				args: {
					overhaul_order: frm.doc.name,
					release_reason: values.release_reason,
					release_notes: values.release_notes,
				},
				freeze: true,
				callback() {
					d.hide();
					frm.reload_doc();
				},
			});
		},
	});
	d.show();
}

function show_not_fixed_dialog(frm, action) {
	const d = new frappe.ui.Dialog({
		title: __(action),
		fields: [
			{
				fieldname: "not_fixed_reason",
				fieldtype: "Select",
				label: __("Not Fixed Reason"),
				options: frappe.meta.get_docfield(
					"Overhaul Order",
					"not_fixed_reason",
					frm.doc.name
				).options,
				reqd: 1,
			},
			{
				fieldname: "resolution_notes",
				fieldtype: "Text Editor",
				label: __("Resolution Notes"),
				default: frm.doc.resolution_notes,
			},
		],
		primary_action_label: __(action),
		primary_action(values) {
			frappe.call({
				method: "overhaul.overhaul.outcome.mark_not_fixed",
				args: {
					overhaul_order: frm.doc.name,
					not_fixed_reason: values.not_fixed_reason,
					resolution_notes: values.resolution_notes,
				},
				freeze: true,
				callback() {
					d.hide();
					frm.reload_doc();
				},
			});
		},
	});
	d.show();
}

const REASON_DIALOGS = {
	Release: show_release_dialog,
	"Mark Unrepairable": (frm) => show_not_fixed_dialog(frm, "Mark Unrepairable"),
	"Mark Unserviceable": (frm) => show_not_fixed_dialog(frm, "Mark Unserviceable"),
};

overhaul.order_ui = {
	// Start Work or End Work sits in the Actions menu beside the workflow actions,
	// so a technician on a phone finds every step in one place.
	add_work_action(frm) {
		frappe.call({
			method: "overhaul.overhaul.work_log.get_work_log_status",
			args: { overhaul_order: frm.doc.name },
			callback({ message }) {
				if (!message) return;
				if (message.has_open_session) {
					frm.dashboard.set_headline_alert(
						__("Work started at {0}", [
							frappe.datetime.str_to_user(message.started_at),
						]),
						"orange"
					);
					frm.page.add_action_item(__("End Work"), () => show_end_work_dialog(frm));
				} else {
					frm.page.add_action_item(__("Start Work"), () =>
						frappe.call({
							method: "overhaul.overhaul.work_log.start_work_log",
							args: { overhaul_order: frm.doc.name },
							freeze: true,
							callback: () => frm.reload_doc(),
						})
					);
				}
			},
		});
	},

	// Release, Mark Unrepairable and Mark Unserviceable need a reason, so they open a
	// reason dialog instead; the dialog applies the action on the server. The pending
	// promise stops Frappe from applying the action a second time.
	before_workflow_action(frm) {
		const show_dialog = REASON_DIALOGS[frm.selected_workflow_action];
		if (!show_dialog) return;
		frappe.dom.unfreeze();
		show_dialog(frm);
		return new Promise(() => {});
	},

	setup_service_mode_visibility(frm) {
		const on_site = frm.doc.service_mode === "On-Site";
		frm.toggle_display("pickup_from_customer", !on_site);
		frm.toggle_display("delivery_to_customer", !on_site);
		frm.toggle_display("pickup_scheduled_at", !on_site);
	},

	setup_batch_indicator(frm) {
		if (frm.doc.total_units > 1 && frm.doc.batch_order_id) {
			const batch = frappe.utils.escape_html(frm.doc.batch_order_id);
			const route = `/desk/overhaul-order?batch_order_id=${encodeURIComponent(
				frm.doc.batch_order_id
			)}`;
			frm.dashboard.set_headline(
				__("Unit {0} of {1} in batch {2}", [
					frappe.utils.escape_html(frm.doc.unit_number || "0x1"),
					frm.doc.total_units,
					`<a href="${route}">${batch}</a>`,
				])
			);
		}
	},

	update_service_charge(frm) {
		if (!frm.doc.device_type || !(frm.perm && frm.perm[1] && frm.perm[1].write)) return;
		frappe.call({
			method: "overhaul.overhaul.pricing.get_device_charge",
			args: {
				device_type: frm.doc.device_type,
				order_type: frm.doc.order_type || "Repair",
			},
			callback(r) {
				if (r.message && !frm.doc.service_charge) {
					frm.set_value("service_charge", r.message.service_charge || 0);
				}
			},
		});
	},

	add_action_buttons(frm) {
		const doc = frm.doc;
		const state = doc.workflow_state;
		const in_house = doc.service_mode === "In-House";
		const deliverable =
			in_house &&
			doc.delivery_to_customer &&
			Boolean(doc.sales_invoice) &&
			DELIVERABLE_STATES.includes(state);
		const is_batch = doc.total_units > 1;
		const parts = doc.items || [];
		const batch_label = frappe.utils.escape_html(doc.batch_order_id || "");

		if (ACTIVE_WORK_STATES.includes(state) && doc.accepted_technician) {
			overhaul.order_ui.add_work_action(frm);
		}

		if (
			in_house &&
			!doc.material_request &&
			parts.some((r) => r.stock_action === "Request Material")
		) {
			frm.add_custom_button(
				__("Material Request"),
				() =>
					call_and_open(
						"overhaul.overhaul.parts.create_material_request",
						{ overhaul_order: doc.name },
						"Material Request",
						frm
					),
				__("Create")
			);
		}

		if (
			parts.some((r) => r.stock_action === "Issue from Stock") &&
			frappe.model.can_create("Stock Entry")
		) {
			frm.add_custom_button(
				__("Stock Entry"),
				() =>
					call_and_open(
						"overhaul.overhaul.parts.create_stock_entry",
						{ overhaul_order: doc.name },
						"Stock Entry",
						frm
					),
				__("Create")
			);
		}

		if (
			BILLABLE_STATES.includes(state) &&
			!doc.sales_invoice &&
			frappe.model.can_create("Sales Invoice")
		) {
			frm.add_custom_button(
				__("Sales Invoice"),
				() =>
					call_and_open(
						"overhaul.overhaul.invoicing.create_sales_invoice",
						{ overhaul_order: doc.name },
						"Sales Invoice",
						frm
					),
				__("Create")
			);
			if (is_batch) {
				frm.add_custom_button(
					__("Batch Sales Invoice"),
					() =>
						frappe.confirm(
							__("Invoice every billable unit in batch {0}?", [batch_label]),
							() =>
								call_and_open(
									"overhaul.overhaul.invoicing.create_batch_sales_invoice",
									{ batch_order_id: doc.batch_order_id },
									"Sales Invoice",
									frm
								)
						),
					__("Create")
				);
			}
		}

		if (deliverable && !doc.delivery_note && frappe.model.can_create("Delivery Note")) {
			frm.add_custom_button(
				__("Delivery Note"),
				() =>
					call_and_open(
						"overhaul.overhaul.delivery.create_delivery_note",
						{ overhaul_order: doc.name },
						"Delivery Note",
						frm
					),
				__("Create")
			);
			if (is_batch) {
				frm.add_custom_button(
					__("Batch Delivery Note"),
					() =>
						frappe.confirm(
							__("Create one Delivery Note for every ready unit in batch {0}?", [
								batch_label,
							]),
							() =>
								call_and_open(
									"overhaul.overhaul.delivery.create_batch_delivery_note",
									{ batch_order_id: doc.batch_order_id },
									"Delivery Note",
									frm
								)
						),
					__("Create")
				);
			}
		}

		if (is_batch && doc.batch_order_id) {
			frm.add_custom_button(__("View Batch Units"), () =>
				frappe.set_route("List", "Overhaul Order", { batch_order_id: doc.batch_order_id })
			);
		}
	},

	setup_queries(frm) {
		const customer_filter = () => ({
			filters: { customer: frm.doc.customer || "___NO_CUSTOMER_SELECTED___" },
		});

		frm.set_query("customer_device", customer_filter);
		frm.set_query("customer_device", "batch_units", customer_filter);

		if (frm.fields_dict.batch_units && frm.fields_dict.batch_units.grid) {
			const grid = frm.fields_dict.batch_units.grid;
			const field = grid.get_field("customer_device");
			if (field) field.get_query = customer_filter;
			for (const grid_row of grid.grid_rows || []) {
				const cell_field =
					grid_row?.columns?.customer_device?.field ||
					grid_row?.get_field?.("customer_device");
				if (cell_field) cell_field.get_query = customer_filter;
			}
			frm.set_query("device_category", "batch_units", () => ({
				query: "overhaul.overhaul.queries.device_category_query",
				filters: { top_level_only: 1 },
			}));
			frm.set_query("device_type", "batch_units", (doc, cdt, cdn) => ({
				query: "overhaul.overhaul.queries.device_query",
				filters: { device_category: locals[cdt]?.[cdn]?.device_category || undefined },
			}));
		}

		frm.set_query("device_category", () => ({
			query: "overhaul.overhaul.queries.device_category_query",
			filters: { top_level_only: 1 },
		}));
		frm.set_query("device_type", () => ({
			query: "overhaul.overhaul.queries.device_query",
			filters: { device_category: frm.doc.device_category || undefined },
		}));
		frm.set_query("item_code", "items", () => ({
			query: "overhaul.overhaul.queries.parts_item_query",
		}));
		frm.set_query("customer_address", () => ({
			query: "frappe.contacts.doctype.address.address.address_query",
			filters: {
				link_doctype: "Customer",
				link_name: frm.doc.customer || "___NO_CUSTOMER_SELECTED___",
			},
		}));
		const tech_query = () => ({
			query: "overhaul.overhaul.technician.technician_query",
			filters: { service_mode: frm.doc.service_mode || undefined },
		});
		frm.set_query("accepted_technician", tech_query);
		frm.set_query("assistant_technician", tech_query);
	},

	sync_device_mismatch(category, device_type, clear_fn) {
		if (!category || !device_type) return;
		Promise.all([
			frappe.db.get_value("Item Group", category, ["lft", "rgt"]),
			frappe.db.get_value("Item Group", device_type, ["lft", "rgt"]),
		]).then(([cat_res, dev_res]) => {
			const cat = cat_res?.message;
			const dev = dev_res?.message;
			if (cat && dev && !(cat.lft < dev.lft && dev.rgt < cat.rgt)) {
				clear_fn();
			}
		});
	},
};
