"""The device catalogue is ERPNext's Item Group tree, limited to groups ticked
"Serviceable Device". Parts and other stock groups stay unticked and never appear
as devices."""

import frappe


def is_device_group(item_group: str | None) -> bool:
	return bool(item_group and frappe.db.get_value("Item Group", item_group, "is_overhaul_device"))


def inherit_device_flag(doc, method=None):
	"""Item Group before_insert: a group created under a device category is a device too."""
	if doc.parent_item_group and not doc.get("is_overhaul_device") and is_device_group(doc.parent_item_group):
		doc.is_overhaul_device = 1
