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
	"""Item Group validate: a group created under a device category, or moved under one, is a
	device too."""
	moved = doc.is_new() or doc.has_value_changed("parent_item_group")
	if moved and not doc.get("overhaul_device") and is_device_group(doc.parent_item_group):
		doc.overhaul_device = 1


def sync_device(doc, method=None):
	"""Item Group on_update: the tick follows the tree. A ticked category ticks the groups under it;
	unticking it unticks them. A ticked device gets its "<device> - Repairing" and
	"<device> - Servicing" Items (created and linked when missing, enabled again on a re-tick);
	an unticked device's Items, or those of a device turned into a category, are disabled, never
	deleted."""
	ticked = bool(doc.get("overhaul_device"))
	if doc.is_group:
		# A device turned into a category stops billing its own Items.
		_set_items_disabled(doc, 1)
		_tick_child_groups(doc, ticked)
	elif ticked:
		_link_device_items(doc)
		_set_items_disabled(doc, 0)
	elif doc.has_value_changed("overhaul_device"):
		_set_items_disabled(doc, 1)


def rename_device_items(doc, method=None, old: str | None = None, new: str | None = None, merge=False):
	"""Item Group after_rename: "<old> - Repairing" becomes "<new> - Repairing" (name and, where the
	Item Code is that name, the code too); an Item named by hand is left alone."""
	if merge or not old or not new:
		return
	for field, suffix in DEVICE_ITEMS:
		item = frappe.db.get_value("Item Group", new, field)
		old_name, new_name = f"{old} - {suffix}", f"{new} - {suffix}"
		if not item or frappe.db.get_value("Item", item, "item_name") != old_name:
			continue
		if item == old_name and not frappe.db.exists("Item", new_name):
			item = frappe.rename_doc("Item", item, new_name)
		frappe.db.set_value("Item", item, "item_name", new_name)


def _tick_child_groups(category, ticked: bool):
	# Unticking reaches the children only when the category itself was just unticked.
	if not ticked and not category.has_value_changed("overhaul_device"):
		return
	# Saving each child runs sync_device again: devices follow, sub-categories go deeper.
	for name in frappe.get_all(
		"Item Group",
		filters={"parent_item_group": category.name, "overhaul_device": int(not ticked)},
		pluck="name",
	):
		child = frappe.get_doc("Item Group", name)
		child.overhaul_device = int(ticked)
		child.save()


def _link_device_items(doc):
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


def _set_items_disabled(device, disabled: int):
	for field, _suffix in DEVICE_ITEMS:
		item = device.get(field)
		if item and frappe.db.get_value("Item", item, "disabled") != disabled:
			item_doc = frappe.get_doc("Item", item)
			item_doc.disabled = disabled
			item_doc.save()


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
