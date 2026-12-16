"""Search queries behind the order form's pickers, built with frappe.qb."""

import frappe
from frappe import _


def _require_order_or_device_read():
	if not (
		frappe.has_permission("Overhaul Order", "read")
		or frappe.has_permission("Overhaul Customer Device", "read")
	):
		frappe.throw(_("Not permitted"), frappe.PermissionError)


def _like(txt: str) -> str:
	return f"%{txt}%"


@frappe.whitelist(methods=["GET", "POST"])
@frappe.validate_and_sanitize_search_inputs
def parts_item_query(doctype: str, txt: str, searchfield: str, start: int, page_len: int, filters: dict):
	"""Item picker for the parts table.

	Returns code, name and unit only: never valuation, standard or purchase rates.
	A technician needs to say which part, not what it costs, and needs no read
	permission on Item to do so.
	"""
	# Whoever may edit an order's parts table may search parts for it.
	frappe.has_permission("Overhaul Order", "write", throw=True)
	filters = frappe._dict(filters or {})
	item = frappe.qb.DocType("Item")
	query = (
		frappe.qb.from_(item)
		.select(item.name, item.item_name, item.stock_uom)
		.where((item.disabled == 0) & (item.is_stock_item == 1))
	)

	if filters.item_group:
		query = query.where(item.item_group == filters.item_group)
	if txt:
		query = query.where(item.name.like(_like(txt)) | item.item_name.like(_like(txt)))

	return [list(row) for row in query.orderby(item.item_name).limit(page_len).offset(start).run()]


def _device_groups():
	group = frappe.qb.DocType("Item Group")
	return group, frappe.qb.from_(group).where(group.is_overhaul_device == 1)


@frappe.whitelist(methods=["GET", "POST"])
@frappe.validate_and_sanitize_search_inputs
def device_category_query(doctype: str, txt: str, searchfield: str, start: int, page_len: int, filters: dict):
	"""Device categories: Item Groups ticked "Serviceable Device" that hold other groups.

	With `parent_category`, that category's sub-categories; with `top_level_only`,
	the categories whose parent is outside the device catalogue.
	"""
	_require_order_or_device_read()
	filters = frappe._dict(filters or {})
	group, query = _device_groups()
	query = query.select(group.name, group.parent_item_group).where(group.is_group == 1)

	if filters.parent_category:
		query = query.where(group.parent_item_group == filters.parent_category)
	elif filters.top_level_only:
		devices = frappe.qb.DocType("Item Group").as_("devices")
		flagged = frappe.qb.from_(devices).select(devices.name).where(devices.is_overhaul_device == 1)
		query = query.where(group.parent_item_group.notin(flagged))
	if txt:
		query = query.where(group.name.like(_like(txt)))

	# The parent is shown so that sub-categories with similar names can be told apart.
	return query.orderby(group.lft).limit(page_len).offset(start).run()


@frappe.whitelist(methods=["GET", "POST"])
@frappe.validate_and_sanitize_search_inputs
def device_query(doctype: str, txt: str, searchfield: str, start: int, page_len: int, filters: dict):
	"""Devices: leaf Item Groups ticked "Serviceable Device", optionally under a category."""
	_require_order_or_device_read()
	filters = frappe._dict(filters or {})
	group, query = _device_groups()
	query = query.select(group.name).where(group.is_group == 0)

	# The deepest node chosen wins; lft/rgt matches its whole subtree.
	category = filters.device_sub_category or filters.device_category
	if category:
		bounds = frappe.db.get_value("Item Group", category, ["lft", "rgt"], as_dict=True)
		if bounds:
			query = query.where((group.lft > bounds.lft) & (group.rgt < bounds.rgt))
	if txt:
		query = query.where(group.name.like(_like(txt)))

	return query.orderby(group.name).limit(page_len).offset(start).run()


def _get_device_category_ancestry(device_type: str) -> dict:
	"""Return top-level device category and immediate sub-category without permission checks."""
	if not device_type:
		return {}

	curr = device_type
	visited = {curr}
	ancestors = []
	while curr:
		parent = frappe.db.get_value("Item Group", curr, "parent_item_group")
		if not parent or parent == "All Item Groups" or parent in visited:
			break
		if not frappe.db.get_value("Item Group", parent, "is_overhaul_device"):
			break
		visited.add(parent)
		ancestors.append(parent)
		curr = parent

	if not ancestors:
		return {}

	top_category = ancestors[-1]
	sub_category = ancestors[0] if len(ancestors) > 1 else None

	return {
		"device_category": top_category,
		"device_sub_category": sub_category,
	}


@frappe.whitelist(methods=["GET", "POST"])
def get_device_category_ancestry(device_type: str):
	"""Returns the top-level device category and immediate sub-category for a given device_type."""
	_require_order_or_device_read()
	return _get_device_category_ancestry(device_type)
