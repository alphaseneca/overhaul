"""Batch intake: several units under one batch id, numbered 0x1 to 0xF."""

import json

import frappe
from frappe import _

BATCH_UNIT_FLAG = "overhaul_batch_unit"

DEVICE_FIELDS = (
	"customer_device",
	"device_category",
	"device_type",
	"order_type",
	"brand",
	"model",
	"serial_no",
)
# Shared by every unit of a batch.
HEADER_FIELDS = (
	"customer",
	"customer_address",
	"priority",
	"intake_source",
	"intake_date",
	"service_mode",
	"order_type",
	"pickup_from_customer",
	"delivery_to_customer",
)


def format_unit_number(value) -> str:
	"""Normalise a unit number to uppercase hex: 1 -> '0x1', '0xa' -> '0xA'."""
	if not value:
		return "0x1"
	if isinstance(value, int):
		return f"0x{value:X}"
	text = str(value).strip()
	try:
		number = int(text[2:], 16) if text.lower().startswith("0x") else int(text)
	except ValueError:
		return text.upper()
	return f"0x{number:X}"


def max_units() -> int:
	return frappe.utils.cint(frappe.db.get_single_value("Overhaul Settings", "max_batch_units")) or 15


def unit_order_id(batch_order_id, unit_number, total_units):
	return f"{batch_order_id}-{unit_number}" if total_units > 1 else batch_order_id


def _parse_unit_index(value) -> int:
	if not value:
		return 0
	text = str(value).strip()
	try:
		return int(text[2:], 16) if text.lower().startswith("0x") else int(text)
	except ValueError:
		return 0


def get_batch_orders(batch_order_id, ptype="read", for_update=False):
	order_dt = frappe.qb.DocType("Overhaul Order")
	query = (
		frappe.qb.from_(order_dt)
		.select(order_dt.name)
		.where(order_dt.batch_order_id == batch_order_id)
		.orderby(order_dt.creation)
	)
	if for_update:
		query = query.for_update()
	names = query.run(pluck=True)
	if not names:
		frappe.throw(_("No orders found for batch {0}").format(batch_order_id))
	orders = [frappe.get_doc("Overhaul Order", name) for name in names]
	for order in orders:
		order.check_permission(ptype)
	return orders


def _new_unit(header, device, batch_order_id, unit_number, total_units):
	order = frappe.new_doc("Overhaul Order")
	order.update(header)
	order.update({field: device.get(field) for field in DEVICE_FIELDS if device.get(field)})
	if order.customer_device:
		order.device_already_registered = 1
	order.batch_order_id = batch_order_id
	order.unit_number = unit_number
	order.total_units = total_units
	order.order_id = unit_order_id(batch_order_id, unit_number, total_units)
	order.issue_description = device.get("issue_description") or header.get("issue_description")
	order.flags[BATCH_UNIT_FLAG] = True
	order.insert()
	return order


def take_first_unit(order):
	"""Batch intake from the order form: the first row is this order, unit 0x1."""
	units = [row for row in order.get("batch_units") or [] if row.device_type]
	if len(units) < 2:
		frappe.throw(_("Add at least two units to a batch."))
	if len(units) > max_units():
		frappe.throw(_("A batch can hold at most {0} units.").format(max_units()))
	first = units[0]
	for field in (
		"customer_device",
		"device_category",
		"device_type",
		"order_type",
		"brand",
		"model",
		"serial_no",
	):
		if first.get(field):
			order.set(field, first.get(field))
	if order.customer_device:
		order.device_already_registered = 1
	order.issue_description = first.issue_description
	order.unit_number = "0x1"
	order.total_units = len(units)
	order.flags.batch_units = [row.as_dict() for row in units[1:]]


def create_remaining_units(order):
	"""After the first unit is saved, each further row becomes its own order."""
	header = {field: order.get(field) for field in HEADER_FIELDS}
	for index, unit in enumerate(order.flags.batch_units, start=2):
		_new_unit(header, unit, order.batch_order_id, format_unit_number(index), order.total_units)
	# The table only collects the units; it is not kept on the order.
	frappe.db.delete("Overhaul Batch Unit", {"parent": order.name, "parenttype": "Overhaul Order"})
	order.db_set("is_batch", 0, update_modified=False)
	order.set("batch_units", [])


@frappe.whitelist(methods=["POST"])
def add_device_to_batch(batch_order_id: str, device: dict | str | None = None) -> dict:
	frappe.has_permission("Overhaul Order", "create", throw=True)
	if not batch_order_id or not isinstance(batch_order_id, str):
		frappe.throw(_("Batch Order ID is required."), frappe.ValidationError)
	if isinstance(device, str):
		try:
			device = json.loads(device)
		except ValueError, TypeError:
			frappe.throw(_("Invalid device payload."), frappe.ValidationError)
	if not isinstance(device, dict):
		frappe.throw(_("Device payload must be a JSON object."), frappe.ValidationError)
	if not device.get("device_type") or not isinstance(device.get("device_type"), str):
		frappe.throw(_("Device Type is required."), frappe.ValidationError)
	existing = get_batch_orders(batch_order_id, ptype="write", for_update=True)
	next_index = max((_parse_unit_index(order.unit_number) for order in existing), default=0) + 1
	total = len(existing) + 1
	limit = max_units()
	if next_index > limit or total > limit:
		frappe.throw(_("A batch can hold at most {0} units").format(limit))

	for order in existing:
		if order.workflow_state in ("Closed", "Cancelled"):
			continue
		unit_number = format_unit_number(order.unit_number)
		order_id = unit_order_id(batch_order_id, unit_number, total)
		values = {"total_units": total, "unit_number": unit_number, "order_id": order_id}
		order.db_set(values, update_modified=False)

	first = existing[0]
	header = {field: first.get(field) for field in HEADER_FIELDS}
	order = _new_unit(header, device, batch_order_id, format_unit_number(next_index), total)
	return order.as_dict()


@frappe.whitelist(methods=["GET", "POST"])
def get_batch_units(batch_order_id: str) -> list:
	frappe.has_permission("Overhaul Order", "read", throw=True)
	if not batch_order_id:
		return []
	return frappe.get_list(
		"Overhaul Order",
		filters={"batch_order_id": batch_order_id},
		fields=[
			"name",
			"order_id",
			"unit_number",
			"total_units",
			"customer_name",
			"device_type",
			"serial_no",
			"workflow_state",
			"sales_invoice",
			"delivery_note",
		],
		order_by="creation asc",
	)
