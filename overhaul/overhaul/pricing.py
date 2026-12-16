"""Service charge and billing item for an order, from its device and order type."""

import frappe
from frappe import _


def get_device_billing_context(order):
	"""Return charge, billing item, label and device type for an order.

	Resolves billing item directly from the Device (Item Group):
	  - If order_type == 'Repair': uses overhaul_repair_item
	  - If order_type == 'Service': uses overhaul_service_item
	"""
	billing_item = None
	label = None
	default_charge = 0
	device_type = order.get("device_type")

	if device_type and frappe.db.exists("Item Group", device_type):
		device_doc = frappe.db.get_value(
			"Item Group",
			device_type,
			["overhaul_repair_item", "overhaul_service_item"],
			as_dict=True,
		)
		if device_doc:
			order_type = order.get("order_type") or "Repair"
			billing_item = (
				device_doc.get("overhaul_repair_item")
				if order_type == "Repair"
				else device_doc.get("overhaul_service_item")
			)
			if billing_item and frappe.db.exists("Item", billing_item):
				item_data = frappe.db.get_value(
					"Item",
					billing_item,
					["item_name", "standard_rate"],
					as_dict=True,
				)
				if item_data:
					label = item_data.get("item_name") or billing_item
					default_charge = item_data.get("standard_rate") or 0

	service_charge = order.get("service_charge")
	if service_charge is None or (isinstance(service_charge, (int, float)) and service_charge == 0):
		service_charge = default_charge

	return {
		"service_charge": service_charge or 0,
		"default_service_charge": default_charge or 0,
		"billing_item": billing_item,
		"label": label or order.get("device_description") or _("Repair Service"),
		"device_type": device_type,
	}


@frappe.whitelist(methods=["GET", "POST"])
def get_device_charge(device_type: str, order_type: str = "Repair") -> dict:
	"""Whitelisted helper for UI to fetch billing item and rate when Device or Order Type changes."""
	frappe.has_permission("Overhaul Order", "read", throw=True)
	# Charges are permission level 1 on the order: only roles allowed to see them get one.
	if 1 not in frappe.get_meta("Overhaul Order").get_permlevel_access("read"):
		frappe.throw(_("Not permitted to see order charges."), frappe.PermissionError)
	dummy_order = frappe._dict(device_type=device_type, order_type=order_type, service_charge=0)
	ctx = get_device_billing_context(dummy_order)
	return {
		"billing_item": ctx["billing_item"],
		"service_charge": ctx["default_service_charge"],
	}
