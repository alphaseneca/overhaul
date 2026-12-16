"""The website service-request Web Form."""

import frappe

WEB_FORM_ROUTE = "repair-order"
INTRODUCTION = "Tell us which device needs attention and what is wrong with it."

WEB_FORM_FIELDS = [
	{
		"fieldname": "brand",
		"fieldtype": "Link",
		"label": "Brand",
		"options": "Brand",
	},
	{
		"fieldname": "device_type",
		"fieldtype": "Link",
		"label": "Device",
		"options": "Item Group",
		"reqd": 1,
	},
	{
		"fieldname": "service_mode",
		"fieldtype": "Select",
		"label": "Service Mode",
		"options": "In-House\nOn-Site",
		"reqd": 1,
	},
	{
		"fieldname": "order_type",
		"fieldtype": "Select",
		"label": "Order Type",
		"options": "Repair\nService",
		"reqd": 1,
	},
	{
		"fieldname": "customer_device",
		"fieldtype": "Link",
		"label": "Registered Device",
		"options": "Overhaul Customer Device",
	},
	{"fieldname": "serial_no", "fieldtype": "Data", "label": "Serial No"},
	{"fieldname": "issue_description", "fieldtype": "Text", "label": "Issue", "reqd": 1},
]


WEB_FORM_CLIENT_SCRIPT = """
// Web form links are preloaded lists; these keep them to what the customer may pick.
const overhaul_options = (field, doctype, query, filters, describe = false) =>
	frappe
		.call("frappe.desk.search.search_link", { doctype, txt: "", query, filters, page_length: 200 })
		.then(({ message }) =>
			frappe.web_form.fields_dict[field].set_data(
				(message || []).map((row) => ({
					value: row.value,
					label: (describe && row.description) || row.label || row.value,
				}))
			)
		);

const overhaul_setup_form = () => {
	// Devices are labelled by model and serial rather than their record ID.
	overhaul_options(
		"customer_device",
		"Overhaul Customer Device",
		"overhaul.overhaul.permissions.website_device_query",
		{},
		true
	);
	// Only serviceable device groups, never parts or other stock groups.
	overhaul_options("device_type", "Item Group", "overhaul.overhaul.queries.device_query", {});
};

// The script may run after the form has loaded, when after_load has already fired.
frappe.web_form.after_load = overhaul_setup_form;
if (frappe.web_form.fields_dict && frappe.web_form.fields_dict.brand) overhaul_setup_form();
"""


def ensure_portal_web_form():
	name = frappe.db.get_value("Web Form", {"route": WEB_FORM_ROUTE})
	web_form = frappe.get_doc("Web Form", name) if name else frappe.new_doc("Web Form")
	if not name:
		# Wording is the business's to change; it is only set when the form is created.
		web_form.update(
			{
				"title": "New Service Request",
				"introduction_text": INTRODUCTION,
				"success_title": "Request received",
				"success_message": "Thank you. We will confirm the visit or drop-off shortly.",
			}
		)
	# Fields and behaviour follow the app and are refreshed on every migrate.
	web_form.update(
		{
			"route": WEB_FORM_ROUTE,
			"doc_type": "Overhaul Order",
			"module": "Overhaul",
			"published": 1,
			"login_required": 1,
			"allow_edit": 0,
			"allow_multiple": 1,
			"apply_document_permissions": 1,
			"client_script": WEB_FORM_CLIENT_SCRIPT,
		}
	)
	web_form.set("web_form_fields", WEB_FORM_FIELDS)
	web_form.save(ignore_permissions=True)


def remove_portal_web_form():
	for name in frappe.get_all("Web Form", filters={"route": WEB_FORM_ROUTE}, pluck="name"):
		frappe.delete_doc("Web Form", name, force=True, ignore_permissions=True)
