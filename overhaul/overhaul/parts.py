"""Parts: technicians request them (Material Request), stores issue them (Stock Entry)."""

import frappe
from frappe import _
from frappe.utils import flt, nowdate

from overhaul.overhaul.access import as_administrator, get_active_company

# In-house work draws on the workshop store, on-site work on field vehicle stock.
WAREHOUSE_SETTING_BY_MODE = {
	"In-House": "in_house_parts_warehouse",
	"On-Site": "on_site_parts_warehouse",
}


def _warehouse_setting(service_mode):
	return WAREHOUSE_SETTING_BY_MODE.get(service_mode, "in_house_parts_warehouse")


def default_warehouse_for_mode(service_mode):
	return frappe.db.get_single_value("Overhaul Settings", _warehouse_setting(service_mode))


def resolve_parts_warehouse(order, rows):
	default = default_warehouse_for_mode(order.service_mode)
	missing = [row.item_code for row in rows if not (row.warehouse or default)]
	if missing:
		frappe.throw(
			_("Set a warehouse for {0} on the parts row or as {1} in Overhaul Settings.").format(
				", ".join(missing), frappe.unscrub(_warehouse_setting(order.service_mode))
			)
		)
	return default


def get_item_rate(item_code: str) -> float:
	"""A part's rate from the parts price list. Retail prices are never used for repairs."""
	price_list = frappe.db.get_single_value("Overhaul Settings", "parts_price_list")
	if not price_list:
		return 0.0
	return flt(
		frappe.db.get_value(
			"Item Price", {"item_code": item_code, "price_list": price_list, "selling": 1}, "price_list_rate"
		)
	)


def on_material_request_submit(doc, method=None):
	if doc.get("overhaul_order"):
		frappe.db.set_value("Overhaul Order", doc.overhaul_order, "material_request", doc.name)


def on_material_request_cancel(doc, method=None):
	"""Clear material_request links on non-final orders so a cancelled request can be re-created."""
	linked = set(frappe.get_all("Overhaul Order", filters={"material_request": doc.name}, pluck="name"))
	if doc.get("overhaul_order"):
		linked.add(doc.overhaul_order)
	for name in linked:
		state = frappe.db.get_value("Overhaul Order", name, "workflow_state")
		if state and state not in ("Closed", "Cancelled"):
			frappe.db.set_value("Overhaul Order", name, "material_request", None)
	item_rows = frappe.get_all(
		"Overhaul Order Item",
		filters={"material_request": doc.name},
		fields=["name", "parent"],
	)
	for row in item_rows:
		state = frappe.db.get_value("Overhaul Order", row.parent, "workflow_state")
		if state and state not in ("Closed", "Cancelled"):
			frappe.db.set_value("Overhaul Order Item", row.name, "material_request", None)


@frappe.whitelist(methods=["POST"])
def create_material_request(overhaul_order: str) -> str:
	"""Raised on the technician's behalf: they may request parts without seeing stock costs."""
	frappe.only_for(("Maintenance User", "Maintenance Manager"))
	order = frappe.get_doc("Overhaul Order", overhaul_order)
	order.check_permission("write")

	if order.material_request and frappe.db.exists(
		"Material Request", {"name": order.material_request, "docstatus": ("<", 2)}
	):
		return order.material_request

	lines = [row for row in order.items if row.stock_action == "Request Material" and row.item_code]
	if not lines:
		frappe.throw(_("Add parts marked Request Material first."))

	warehouse = resolve_parts_warehouse(order, lines)
	request = frappe.new_doc("Material Request")
	request.material_request_type = "Material Issue"
	request.schedule_date = nowdate()
	request.company = get_active_company()
	request.overhaul_order = order.name
	for row in lines:
		request.append(
			"items",
			{
				"item_code": row.item_code,
				"qty": row.qty,
				"warehouse": row.warehouse or warehouse,
				"schedule_date": nowdate(),
			},
		)
	# Filling item details needs read access to Item, which technicians deliberately lack
	# (it shows stock rates). The order's write permission was checked above.
	with as_administrator() as requester:
		request.insert()
	request.db_set("owner", requester, update_modified=False)

	order.db_set("material_request", request.name)
	for row in lines:
		row.db_set("material_request", request.name)
	return request.name


@frappe.whitelist(methods=["POST"])
def create_stock_entry(overhaul_order: str) -> str:
	order = frappe.get_doc("Overhaul Order", overhaul_order)
	order.check_permission("write")
	if not frappe.has_permission("Stock Entry", "create"):
		frappe.throw(
			_("Only a Stock User can issue stock. Request the part instead."),
			frappe.PermissionError,
		)

	lines = [row for row in order.items if row.stock_action == "Issue from Stock" and row.item_code]
	if not lines:
		frappe.throw(_("Add parts marked Issue from Stock first."))

	existing = frappe.db.get_value("Stock Entry", {"overhaul_order": order.name, "docstatus": ("<", 2)})
	if existing:
		frappe.throw(_("Stock Entry {0} already exists for this order").format(existing))

	warehouse = resolve_parts_warehouse(order, lines)
	entry = frappe.new_doc("Stock Entry")
	entry.stock_entry_type = "Material Issue"
	entry.company = get_active_company()
	entry.overhaul_order = order.name
	for row in lines:
		entry.append(
			"items", {"item_code": row.item_code, "qty": row.qty, "s_warehouse": row.warehouse or warehouse}
		)
	entry.insert()

	for row in lines:
		row.db_set("stock_entry", entry.name)
	return entry.name
