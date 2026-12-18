"""Device selection validation and customer device syncing for Overhaul Order."""

import frappe
from frappe import _

from overhaul.overhaul.device_catalogue import is_device_group
from overhaul.overhaul.queries import _get_device_category_ancestry


def is_descendant(doctype: str, ancestor: str, node: str) -> bool:
	"""Return True if node lies strictly inside ancestor's nested-set bounds."""
	bounds = frappe.db.get_value(doctype, ancestor, ["lft", "rgt"], as_dict=True)
	target = frappe.db.get_value(doctype, node, ["lft", "rgt"], as_dict=True)
	if not bounds or not target:
		return True
	return bounds.lft < target.lft and target.rgt < bounds.rgt


def validate_device_selection(order):
	"""Ensure device is a leaf repair and service Item Group consistent with device_category."""
	if not order.device:
		return

	if not is_device_group(order.device):
		frappe.throw(_("{0} is not a repair and service device.").format(order.device))
	if frappe.db.get_value("Item Group", order.device, "is_group"):
		frappe.throw(_("{0} is a category. Choose a specific device.").format(order.device))

	anc = _get_device_category_ancestry(order.device)
	if anc.get("device_category") and not order.device_category:
		order.device_category = anc["device_category"]

	if not order.device_category:
		frappe.throw(_("Device {0} is not under a Device Category.").format(order.device))
	if not is_descendant("Item Group", order.device_category, order.device):
		frappe.throw(
			_("Device {0} does not belong to category {1}").format(order.device, order.device_category)
		)


def sync_customer_device(order):
	"""Populate order device fields from a linked Overhaul Customer Device and verify ownership."""
	device = frappe.db.get_value(
		"Overhaul Customer Device",
		order.customer_device,
		[
			"customer",
			"device_category",
			"brand",
			"device",
			"model_name",
			"serial_number",
			"reported_issue",
		],
		as_dict=True,
	)
	if not device:
		return

	if device.customer and device.customer != order.customer:
		frappe.throw(_("This device belongs to another customer."))

	if device.get("device_category") and not order.device_category:
		order.device_category = device.device_category
	if device.brand:
		order.brand = device.brand
	if device.device:
		order.device = device.device
	if device.model_name:
		order.model = device.model_name
		parts = [p for p in (device.brand, device.model_name) if p]
		if parts:
			order.device_description = " ".join(parts)
	if device.serial_number:
		order.serial_no = device.serial_number
	if device.reported_issue and not order.issue_description:
		order.issue_description = device.reported_issue


def ensure_customer_device(order):
	"""Link or auto-register an Overhaul Customer Device for the order's customer."""
	if not order.get("customer") or not order.get("device"):
		return
	if not frappe.db.exists("Customer", order.customer):
		return

	existing = None
	if order.get("serial_no"):
		existing = frappe.db.get_value(
			"Overhaul Customer Device",
			{"customer": order.customer, "serial_number": order.get("serial_no")},
			"name",
		)
	if not existing and order.get("brand") and order.get("model"):
		existing = frappe.db.get_value(
			"Overhaul Customer Device",
			{
				"customer": order.customer,
				"device": order.device,
				"brand": order.get("brand"),
				"model_name": order.get("model"),
			},
			"name",
		)

	if existing:
		order.customer_device = existing
		return

	try:
		device = frappe.new_doc("Overhaul Customer Device")
		device.customer = order.customer
		device.device_category = order.get("device_category")
		device.device = order.device
		device.brand = order.get("brand")
		device.model_name = order.get("model") or order.get("model_name")
		device.serial_number = order.get("serial_no")
		device.reported_issue = frappe.utils.strip_html(order.get("issue_description") or "").strip()
		device.flags.ignore_permissions = True
		device.insert(ignore_permissions=True)
		order.customer_device = device.name
	except Exception:
		frappe.log_error(title="Failed to auto-register customer device")
