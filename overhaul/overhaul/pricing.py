"""The repair or service Item of an order and its price, from the order's device and type."""

import frappe
from frappe import _
from frappe.utils import flt


def get_device_billing_context(order):
	"""The device's Default Repair Item (repair orders) or Default Service Item, and its price."""
	device = order.get("device")
	field = (
		"overhaul_repair_item"
		if (order.get("order_type") or "Repair") == "Repair"
		else "overhaul_service_item"
	)
	billing_item = frappe.db.get_value("Item Group", device, field) if device else None
	label = frappe.db.get_value("Item", billing_item, "item_name") if billing_item else None
	return {
		"billing_item": billing_item,
		"label": label or billing_item or order.get("device_description") or _("Repair Service"),
		"rate": item_selling_rate(billing_item) if billing_item else 0,
		"device": device,
	}


def item_selling_rate(item_code: str) -> float:
	"""The Item's price in Selling Settings' default price list, where ERPNext keeps an Item's selling rate."""
	price_list = frappe.db.get_single_value("Selling Settings", "selling_price_list")
	if not price_list:
		return 0
	return flt(
		frappe.db.get_value(
			"Item Price", {"item_code": item_code, "price_list": price_list, "selling": 1}, "price_list_rate"
		)
	)
