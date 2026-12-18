"""Data for the website customer's My Account pages.

Website customers see their own Customer's orders, devices and account summary only.
Order costs appear once the order is Ready to Bill; technicians and internal notes
never appear.
"""

import frappe
from frappe import _
from frappe.utils import flt

from overhaul.overhaul.permissions import get_website_customer
from overhaul.overhaul.pricing import get_device_billing_context

STAGES = (
	("Received", ("Draft", "Open")),
	("In Service", ("In Repair", "In Servicing", "Repaired", "Serviced", "Unrepairable", "Unserviceable")),
	("Ready", ("Ready to Bill", "Waiting For Delivery")),
	("In Delivery", ("Sent for Delivery",)),
	("Delivered", ("Delivered", "Closed")),
)
COSTED_STATES = ("Ready to Bill", "Waiting For Delivery", "Sent for Delivery", "Delivered", "Closed")
ORDER_FIELDS = [
	"name",
	"customer",
	"customer_name",
	"order_id",
	"device_description",
	"device",
	"brand",
	"serial_no",
	"order_type",
	"service_mode",
	"workflow_state",
	"intake_date",
	"delivered_at",
	"creation",
]


def require_customer():
	customer = get_website_customer()
	if not customer:
		raise frappe.PermissionError(_("This page is for users linked to a Customer."))
	return customer


def stage_of(state):
	if state == "Cancelled":
		return "Cancelled"
	return next((label for label, states in STAGES if state in states), "Received")


def _with_stage(order):
	order["stage"] = stage_of(order.workflow_state)
	return order


def list_orders(customer):
	orders = frappe.get_all(
		"Overhaul Order",
		filters={"customer": customer},
		fields=[*ORDER_FIELDS, "total_amount"],
		order_by="creation desc",
	)
	for order in orders:
		_with_stage(order)
		if order.workflow_state not in COSTED_STATES:
			order.total_amount = None
	return orders


def get_order(customer, name):
	# A JSON request body can send a filter list here; only a plain name is an order.
	if not isinstance(name, str):
		raise frappe.PermissionError(_("Order not found"))
	order = frappe.db.get_value(
		"Overhaul Order",
		name,
		[
			*ORDER_FIELDS,
			"issue_description",
			"order_type",
			"not_fixed_reason",
			"front_desk_charge",
			"parts_total",
			"total_amount",
		],
		as_dict=True,
	)
	if not order or customer != order.customer:
		raise frappe.PermissionError(_("Order not found"))
	_with_stage(order)
	order.timeline = [
		{"label": label, "done": i <= _stage_index(order.stage)} for i, (label, _states) in enumerate(STAGES)
	]
	order.costed = order.workflow_state in COSTED_STATES
	if order.costed:
		charge = get_device_billing_context(order)
		order.charge_label = charge["label"]
		order.charge = 0 if order.not_fixed_reason else charge["rate"]
		order.parts = frappe.get_all(
			"Overhaul Order Item",
			filters={"parenttype": "Overhaul Order", "parent": order.name, "item_code": ("is", "set")},
			fields=["item_name", "item_code", "qty", "rate"],
			order_by="idx",
		)
	else:
		for field in ("front_desk_charge", "parts_total", "total_amount"):
			order[field] = None
	return order


def _stage_index(stage):
	labels = [label for label, _states in STAGES]
	return labels.index(stage) if stage in labels else -1


def list_devices(customer):
	return frappe.get_all(
		"Overhaul Customer Device",
		filters={"customer": customer},
		fields=[
			"name",
			"model_name",
			"device",
			"brand",
			"serial_number",
			"purchase_date",
			"warranty_expiry_date",
		],
		order_by="creation desc",
	)


def account_summary(customer):
	invoices = frappe.get_all(
		"Sales Invoice",
		filters={"customer": customer, "docstatus": 1},
		fields=["name", "posting_date", "grand_total", "outstanding_amount", "currency"],
		order_by="posting_date desc",
	)
	billed = sum(flt(i.grand_total) for i in invoices)
	outstanding = sum(flt(i.outstanding_amount) for i in invoices)
	return {
		"invoices": invoices,
		"billed": billed,
		"paid": billed - outstanding,
		"outstanding": outstanding,
		"currency": invoices[0].currency if invoices else frappe.db.get_default("currency"),
	}
