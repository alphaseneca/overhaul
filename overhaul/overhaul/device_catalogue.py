"""The device catalogue is ERPNext's Item Group tree, limited to groups ticked
"Repair and Service Device". Groups that hold other groups are categories; the rest are devices.
A device's repair and service are Items of its own group."""

import frappe
from frappe import _

# (Item Group field, Item name suffix) for the two Items every device is billed with.
DEVICE_ITEMS = (("overhaul_repair_item", "Repairing"), ("overhaul_service_item", "Servicing"))


def is_device_group(item_group: str | None) -> bool:
	return bool(item_group and frappe.db.get_value("Item Group", item_group, "overhaul_device"))


def inherit_device_flag(doc, method=None):
	"""Item Group before_insert: a group created under a device category is a device too."""
	if doc.parent_item_group and not doc.get("overhaul_device") and is_device_group(doc.parent_item_group):
		doc.overhaul_device = 1


def make_device_items(doc, method=None):
	"""Item Group on_update: a device gets "<device> - Repairing" and "<device> - Servicing" Items,
	linked as its Default Repair Item and Default Service Item, unless those are already set."""
	if doc.is_group or not doc.get("overhaul_device"):
		return
	linked = []
	for field, suffix in DEVICE_ITEMS:
		if doc.get(field):
			continue
		name = f"{doc.name} - {suffix}"
		item = frappe.db.get_value("Item", {"item_name": name, "item_group": doc.name}) or _new_service_item(
			name, doc.name
		)
		doc.db_set(field, item)
		linked.append(name)
	if linked:
		frappe.msgprint(
			_("Linked {0}. Set their selling prices on the Items.").format(", ".join(linked)), alert=True
		)


def _new_service_item(item_name: str, item_group: str) -> str:
	item = frappe.new_doc("Item")
	item.update(
		{
			# With Item Naming By "Naming Series" ERPNext replaces this code with the next number.
			"item_code": item_name,
			"item_name": item_name,
			"item_group": item_group,
			"is_stock_item": 0,
			"stock_uom": frappe.db.get_single_value("Stock Settings", "stock_uom") or "Nos",
		}
	)
	item.insert()
	return item.name
