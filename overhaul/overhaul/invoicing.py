"""Sales Invoices for one order or a whole batch."""

import frappe
from frappe import _
from frappe.model.workflow import apply_workflow

from overhaul.overhaul.access import as_administrator, get_active_company
from overhaul.overhaul.batch_intake import get_batch_orders
from overhaul.overhaul.pricing import get_device_billing_context

BILLABLE_STATES = ("Ready to Bill", "Waiting For Delivery", "Sent for Delivery", "Delivered")


def is_valid_sales_invoice(order) -> bool:
	"""True when the order's Sales Invoice is submitted, for its customer, and made for it or its batch."""
	if not order.sales_invoice or not order.customer:
		return False
	invoiced_order = frappe.db.get_value(
		"Sales Invoice",
		{"name": order.sales_invoice, "customer": order.customer, "docstatus": 1},
		"overhaul_order",
	)
	if not invoiced_order:
		return False
	return invoiced_order == order.name or (
		bool(order.batch_order_id)
		and frappe.db.get_value("Overhaul Order", invoiced_order, "batch_order_id") == order.batch_order_id
	)


def make_sales_invoice(orders):
	"""Build an unsaved Sales Invoice for orders billed to one party."""
	parties = {order.customer for order in orders}
	if len(parties) != 1:
		frappe.throw(_("All orders on one invoice must be billed to the same customer."))
	company = get_active_company()
	invoice = frappe.new_doc("Sales Invoice")
	invoice.customer = parties.pop()
	invoice.company = company
	invoice.currency = frappe.get_cached_value("Company", company, "default_currency")
	price_list = frappe.db.get_single_value("Overhaul Settings", "parts_price_list")
	if price_list:
		invoice.selling_price_list = price_list
	# A batch invoice names its first unit; the other units are found by batch.
	invoice.overhaul_order = orders[0].name
	if len(orders) > 1:
		invoice.remarks = _("Batch {0}").format(orders[0].batch_order_id)

	income_account = frappe.get_cached_value("Company", company, "default_income_account")
	front_desk_item = frappe.db.get_single_value("Overhaul Settings", "front_desk_charge_item")

	def charge_line(order, item_code, label, rate, description):
		row = {"qty": 1, "rate": rate, "description": description, "overhaul_order": order.name}
		if item_code:
			row["item_code"] = item_code
		else:
			row.update({"item_name": label, "uom": "Nos", "income_account": income_account})
		invoice.append("items", row)

	for order in orders:
		prefix = f"[{order.order_id}] " if len(orders) > 1 else ""
		context = get_device_billing_context(order)
		if order.front_desk_charge:
			charge_line(
				order,
				front_desk_item,
				_("Front Desk Charge"),
				order.front_desk_charge,
				_("{0}Front desk charge").format(prefix),
			)
		# An unrepaired device is not charged for the repair or service.
		if not order.not_fixed_reason:
			if not context["billing_item"]:
				field = (
					_("Default Repair Item") if order.order_type == "Repair" else _("Default Service Item")
				)
				frappe.throw(_("Set {0} on device {1} first.").format(field, order.device))
			charge_line(
				order,
				context["billing_item"],
				context["label"],
				context["rate"],
				f"{prefix}{context['label']}",
			)
		for part in order.items:
			if part.item_code:
				invoice.append(
					"items",
					{
						"item_code": part.item_code,
						"qty": part.qty,
						"rate": part.rate or 0,
						"description": f"{prefix}{part.item_name or part.item_code}",
						"overhaul_order": order.name,
					},
				)
	return invoice


def _insert_invoice(orders):
	frappe.has_permission("Sales Invoice", "create", throw=True)
	invoice = make_sales_invoice(orders)
	invoice.insert()
	for order in orders:
		order.db_set("sales_invoice", invoice.name)
	return invoice.name


@frappe.whitelist(methods=["POST"])
def create_sales_invoice(overhaul_order: str) -> str:
	# Row lock: a second request waits here and then sees the first one's invoice.
	order = frappe.get_doc("Overhaul Order", overhaul_order, for_update=True)
	order.check_permission("write")
	if order.sales_invoice and frappe.db.exists("Sales Invoice", order.sales_invoice):
		frappe.throw(_("Sales Invoice {0} already exists for this order").format(order.sales_invoice))
	if order.workflow_state not in BILLABLE_STATES:
		frappe.throw(
			_(
				"A Sales Invoice can be created only when the order is Ready to Bill, Waiting For Delivery, Sent for Delivery, or Delivered"
			)
		)
	return _insert_invoice([order])


@frappe.whitelist(methods=["POST"])
def create_batch_sales_invoice(batch_order_id: str) -> str:
	orders = [
		order
		for order in get_batch_orders(batch_order_id, ptype="write", for_update=True)
		if not order.sales_invoice and order.workflow_state in BILLABLE_STATES
	]
	if not orders:
		frappe.throw(_("No unbilled orders in batch {0} are ready for invoicing").format(batch_order_id))
	return _insert_invoice(orders)


def _linked_orders(invoice):
	names = set(frappe.get_all("Overhaul Order", filters={"sales_invoice": invoice.name}, pluck="name"))
	if invoice.get("overhaul_order"):
		names.add(invoice.overhaul_order)
	return sorted(names)


def on_sales_invoice_submit(doc, method=None):
	"""Move deliverable In-House orders from Ready to Bill to Waiting For Delivery on invoice submit."""
	for name in _linked_orders(doc):
		order = frappe.get_doc("Overhaul Order", name)
		if order.sales_invoice != doc.name:
			order.db_set("sales_invoice", doc.name)
		if (
			order.workflow_state == "Ready to Bill"
			and order.service_mode == "In-House"
			and order.delivery_to_customer
		):
			with as_administrator():
				apply_workflow(order, "Send for Delivery")


def on_sales_invoice_cancel(doc, method=None):
	"""Clear sales_invoice link (and rewind un-dispatched orders) if a Sales Invoice is cancelled."""
	for name in frappe.get_all("Overhaul Order", filters={"sales_invoice": doc.name}, pluck="name"):
		order = frappe.db.get_value("Overhaul Order", name, ["workflow_state", "delivery_note"], as_dict=True)
		if not order or order.workflow_state in ("Closed", "Cancelled"):
			continue
		values = {"sales_invoice": None}
		if order.workflow_state == "Waiting For Delivery" and not order.delivery_note:
			values.update({"workflow_state": "Ready to Bill", "status": "Ready to Bill"})
		frappe.db.set_value("Overhaul Order", name, values)
