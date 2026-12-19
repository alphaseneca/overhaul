"""Fields Overhaul adds to standard ERPNext doctypes."""

import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields


def _order_link(insert_after):
	return {
		"fieldname": "overhaul_order",
		"label": "Overhaul Order",
		"fieldtype": "Link",
		"options": "Overhaul Order",
		"insert_after": insert_after,
		"read_only": 1,
		"no_copy": 1,
		"search_index": 1,
	}


CUSTOM_FIELDS = {
	"Delivery Note": [_order_link("customer")],
	"Delivery Note Item": [_order_link("item_code")],
	"Material Request": [_order_link("company")],
	"Stock Entry": [_order_link("company")],
	"Sales Invoice": [_order_link("customer")],
	"Sales Invoice Item": [_order_link("item_code")],
	"Item Group": [
		{
			"fieldname": "overhaul_section",
			"label": "Overhaul Repair and Service",
			"fieldtype": "Section Break",
			# The root group holds every group; it is never a device or a category.
			"depends_on": "eval:doc.parent_item_group",
			"insert_after": "image",
			"collapsible": 1,
		},
		{
			"fieldname": "overhaul_device",
			"label": "Repair and Service Device",
			"fieldtype": "Check",
			"insert_after": "overhaul_section",
		},
		{
			"fieldname": "overhaul_repair_item",
			"label": "Default Repair Item",
			"fieldtype": "Link",
			"options": "Item",
			"insert_after": "overhaul_device",
			"depends_on": "eval:doc.overhaul_device && !doc.is_group",
		},
		{
			"fieldname": "overhaul_service_item",
			"label": "Default Service Item",
			"fieldtype": "Link",
			"options": "Item",
			"insert_after": "overhaul_repair_item",
			"depends_on": "eval:doc.overhaul_device && !doc.is_group",
		},
		{
			"fieldname": "overhaul_enable_followup",
			"label": "Enable Post-Sales Follow-Up",
			"fieldtype": "Check",
			"default": "1",
			"insert_after": "overhaul_service_item",
			# Follow-up is read from a sold Item's own group, and Items sit only in devices.
			"depends_on": "eval:doc.overhaul_device && !doc.is_group",
		},
		{
			"fieldname": "overhaul_followup_days",
			"label": "Follow-Up After (Days)",
			"fieldtype": "Int",
			"default": "180",
			"insert_after": "overhaul_enable_followup",
			"depends_on": "eval:doc.overhaul_device && !doc.is_group && doc.overhaul_enable_followup",
		},
		{
			"fieldname": "overhaul_followup_action",
			"label": "Follow-Up Action",
			"fieldtype": "Select",
			"options": "Front Desk Call Task\nAutomated Customer Notification\nBoth",
			"default": "Both",
			"insert_after": "overhaul_followup_days",
			"depends_on": "eval:doc.overhaul_device && !doc.is_group && doc.overhaul_enable_followup",
		},
	],
	"Designation": [
		{
			"fieldname": "overhaul_commission_section",
			"label": "Overhaul Commission",
			"fieldtype": "Section Break",
			"insert_after": "description",
		},
		{
			"fieldname": "overhaul_accepted_technician_commission_percent",
			"label": "Accepted Technician Commission %",
			"fieldtype": "Percent",
			"insert_after": "overhaul_commission_section",
			"description": "Share of the billed repair or service for the primary technician.",
		},
		{
			"fieldname": "overhaul_assistant_technician_commission_percent",
			"label": "Assistant Technician Commission %",
			"fieldtype": "Percent",
			"insert_after": "overhaul_accepted_technician_commission_percent",
			"description": "Share of the billed repair or service for an assistant technician.",
		},
	],
}


def ensure_custom_fields():
	# Tagged with the module so that Frappe removes them when the app is uninstalled.
	fields = {dt: [{**df, "module": "Overhaul"} for df in dfs] for dt, dfs in CUSTOM_FIELDS.items()}
	create_custom_fields(fields, ignore_validate=True)
