"""Delivery Notes and native dispatch tracking (Delivery Trip / Shipment) for Overhaul Orders.

Creating and submitting a Delivery Note leaves deliverable orders in ``Waiting For Delivery``.
Handing the equipment off to a rider (``Delivery Trip`` submit) or carrier (``Shipment`` submit /
booked / ``In Progress``) transitions orders to ``Sent for Delivery``. Actual delivery confirmation
(Delivery Stop ``visited = 1`` or Shipment ``tracking_status == "Delivered"`` / ``status == "Completed"``)
transitions orders to ``Delivered``.
"""

import frappe
from frappe import _
from frappe.contacts.doctype.address.address import get_default_address
from frappe.contacts.doctype.contact.contact import get_default_contact
from frappe.model.workflow import apply_workflow

from overhaul.overhaul.access import as_administrator, get_active_company
from overhaul.overhaul.batch_intake import get_batch_orders
from overhaul.overhaul.commission import reverse_payroll_commissions
from overhaul.overhaul.invoicing import is_valid_sales_invoice
from overhaul.overhaul.pricing import get_device_billing_context

DELIVERABLE_STATES = ("Ready to Bill", "Waiting For Delivery")


def _shipping_address(order):
	return order.customer_address or get_default_address(
		"Customer", order.customer, sort_key="is_shipping_address"
	)


def _delivery_item(order):
	item = get_device_billing_context(order)["billing_item"]
	if not item:
		frappe.throw(
			_("Set a Billing Item on device {0} ({1}) before creating a Delivery Note").format(
				order.device_type or order.name, order.order_type or "Repair"
			)
		)
	return item


def _validate_deliverable(order):
	if order.service_mode == "On-Site":
		frappe.throw(_("Order {0} is On-Site and has nothing to deliver").format(order.name))
	if not order.delivery_to_customer:
		frappe.throw(_("Order {0} is not marked for delivery to the customer").format(order.name))
	if not is_valid_sales_invoice(order):
		frappe.throw(
			_("Submit a Sales Invoice for customer {0} on order {1} before creating a Delivery Note").format(
				order.customer, order.name
			)
		)


def make_delivery_note(orders):
	"""Build an unsaved Delivery Note for orders of a single customer."""
	if len({order.customer for order in orders}) != 1:
		frappe.throw(_("All orders on one Delivery Note must belong to the same customer"))
	for order in orders:
		_validate_deliverable(order)

	address = _shipping_address(orders[0])
	if not address:
		frappe.throw(_("Set an address on the order or a shipping address on the customer."))

	note = frappe.new_doc("Delivery Note")
	note.customer = orders[0].customer
	note.company = get_active_company()
	note.shipping_address_name = address
	note.contact_person = get_default_contact("Customer", orders[0].customer)
	if len(orders) == 1:
		note.overhaul_order = orders[0].name
	else:
		note.instructions = _("Batch {0}").format(orders[0].batch_order_id)

	for order in orders:
		row = {
			"item_code": _delivery_item(order),
			"qty": 1,
			"description": order.device_description or order.order_id,
			"overhaul_order": order.name,
		}
		if order.serial_no and frappe.db.exists("Serial No", order.serial_no):
			row["serial_no"] = order.serial_no
		note.append("items", row)
	return note


def _insert_delivery_note(orders):
	frappe.has_permission("Delivery Note", "create", throw=True)
	note = make_delivery_note(orders)
	note.insert()
	for order in orders:
		order.db_set("delivery_note", note.name)
	return note.name


@frappe.whitelist(methods=["POST"])
def create_delivery_note(overhaul_order: str) -> str:
	# Row lock: a second request waits here and then sees the first one's Delivery Note.
	order = frappe.get_doc("Overhaul Order", overhaul_order, for_update=True)
	order.check_permission("write")
	if order.delivery_note and frappe.db.exists("Delivery Note", order.delivery_note):
		return order.delivery_note
	if order.workflow_state not in DELIVERABLE_STATES:
		frappe.throw(
			_("A Delivery Note can be created only when the order is Ready to Bill or Waiting For Delivery")
		)
	return _insert_delivery_note([order])


@frappe.whitelist(methods=["POST"])
def create_batch_delivery_note(batch_order_id: str) -> str:
	orders = [
		order
		for order in get_batch_orders(batch_order_id, ptype="write")
		if not order.delivery_note
		and order.delivery_to_customer
		and order.service_mode != "On-Site"
		and order.workflow_state in DELIVERABLE_STATES
	]
	if not orders:
		frappe.throw(_("No units in batch {0} are ready for delivery").format(batch_order_id))
	return _insert_delivery_note(orders)


def _linked_orders(delivery_note):
	names = {row.overhaul_order for row in delivery_note.items if row.get("overhaul_order")}
	if delivery_note.get("overhaul_order"):
		names.add(delivery_note.overhaul_order)
	return sorted(names)


def _orders_for_delivery_notes(delivery_notes):
	notes = [dn for dn in (delivery_notes or []) if dn]
	if not notes:
		return []
	header_orders = frappe.get_all(
		"Delivery Note",
		filters={"name": ("in", notes), "overhaul_order": ("is", "set")},
		pluck="overhaul_order",
	)
	item_orders = frappe.get_all(
		"Delivery Note Item",
		filters={"parent": ("in", notes), "overhaul_order": ("is", "set")},
		pluck="overhaul_order",
		distinct=True,
	)
	return sorted({*header_orders, *item_orders})


def _apply_workflow_as_admin(order, action):
	if not is_valid_sales_invoice(order):
		return False
	with as_administrator():
		apply_workflow(order, action)
	return True


def _rewind_orders(order_names, from_states, target_state, clear_fields=None):
	for name in order_names:
		state = frappe.db.get_value("Overhaul Order", name, "workflow_state")
		if not state or state in ("Closed", "Cancelled"):
			continue
		values = dict(clear_fields or {})
		if state in from_states:
			values.update({"workflow_state": target_state, "status": target_state})
			if target_state not in ("Delivered", "Closed"):
				values["delivered_at"] = None
				if state == "Delivered":
					reverse_payroll_commissions(name)
		if values:
			frappe.db.set_value("Overhaul Order", name, values)


def on_delivery_note_submit(doc, method=None):
	"""Record delivery_note link on orders; leave dispatch/delivery to Delivery Trip or Shipment."""
	for name in _linked_orders(doc):
		order = frappe.get_doc("Overhaul Order", name)
		if order.delivery_note != doc.name:
			order.db_set("delivery_note", doc.name)
		if (
			order.workflow_state == "Ready to Bill"
			and order.service_mode == "In-House"
			and order.delivery_to_customer
		):
			_apply_workflow_as_admin(order, "Send for Delivery")


def on_delivery_note_cancel(doc, method=None):
	_rewind_orders(
		_linked_orders(doc),
		from_states=("Sent for Delivery", "Delivered"),
		target_state="Waiting For Delivery",
		clear_fields={"delivery_note": None},
	)


def _sync_delivery_trip(doc):
	for stop in doc.delivery_stops:
		if not stop.delivery_note:
			continue
		for name in _orders_for_delivery_notes([stop.delivery_note]):
			order = frappe.get_doc("Overhaul Order", name)
			if order.delivery_trip != doc.name:
				order.db_set("delivery_trip", doc.name)
			if doc.docstatus != 1:
				continue
			if stop.visited:
				if order.workflow_state in ("Waiting For Delivery", "Sent for Delivery"):
					_apply_workflow_as_admin(order, "Mark Delivered")
			else:
				if order.workflow_state == "Waiting For Delivery":
					_apply_workflow_as_admin(order, "Dispatch")
				elif order.workflow_state == "Delivered":
					_rewind_orders([name], ("Delivered",), "Sent for Delivery")


def on_delivery_trip_submit(doc, method=None):
	_sync_delivery_trip(doc)


def on_delivery_trip_update_after_submit(doc, method=None):
	_sync_delivery_trip(doc)


def on_delivery_trip_cancel(doc, method=None):
	notes = [stop.delivery_note for stop in doc.delivery_stops if stop.delivery_note]
	_rewind_orders(
		_orders_for_delivery_notes(notes),
		from_states=("Sent for Delivery", "Delivered"),
		target_state="Waiting For Delivery",
		clear_fields={"delivery_trip": None},
	)


def _sync_shipment(doc):
	notes = [row.delivery_note for row in doc.get("shipment_delivery_note", []) if row.get("delivery_note")]
	for name in _orders_for_delivery_notes(notes):
		order = frappe.get_doc("Overhaul Order", name)
		if order.shipment != doc.name:
			order.db_set("shipment", doc.name)
		if doc.docstatus != 1:
			continue
		if doc.get("tracking_status") == "Delivered" or doc.get("status") == "Completed":
			if order.workflow_state in ("Waiting For Delivery", "Sent for Delivery"):
				_apply_workflow_as_admin(order, "Mark Delivered")
		elif doc.get("tracking_status") == "In Progress" or doc.get("status") in ("Submitted", "Booked"):
			if order.workflow_state == "Waiting For Delivery":
				_apply_workflow_as_admin(order, "Dispatch")


def on_shipment_event(doc, method=None):
	_sync_shipment(doc)


def on_shipment_cancel(doc, method=None):
	notes = [row.delivery_note for row in doc.get("shipment_delivery_note", []) if row.get("delivery_note")]
	order_names = set(_orders_for_delivery_notes(notes))
	order_names.update(frappe.get_all("Overhaul Order", filters={"shipment": doc.name}, pluck="name"))
	_rewind_orders(
		sorted(order_names),
		from_states=("Sent for Delivery", "Delivered"),
		target_state="Waiting For Delivery",
		clear_fields={"shipment": None},
	)


def on_shipment_comment(doc, method=None):
	"""Catch logistics_integration tracking updates (which use db_set + add_comment)."""
	if doc.get("reference_doctype") != "Shipment" or not doc.get("reference_name"):
		return
	if not frappe.db.exists("Shipment", doc.reference_name):
		return
	_sync_shipment(frappe.get_doc("Shipment", doc.reference_name))
