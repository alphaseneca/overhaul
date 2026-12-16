"""Permission, identity, and billing guards for Overhaul Order."""

import frappe
from frappe import _
from frappe.utils import cint, flt

from overhaul.overhaul.batch_intake import BATCH_UNIT_FLAG
from overhaul.overhaul.invoicing import is_valid_sales_invoice
from overhaul.overhaul.permissions import get_website_customer, is_technician_only, is_website_customer
from overhaul.overhaul.technician import get_employee_for_user

IDENTITY_FIELDS = ("batch_order_id", "order_id", "unit_number")
BILLING_ROLES = frozenset({"System Manager", "Maintenance Manager", "Sales User", "Accounts User"})


def _get_before(order):
	before = order.get_doc_before_save()
	if not before:
		order.load_doc_before_save()
		before = order.get_doc_before_save()
	return before


def refuse_changes_once_finished(order):
	"""Closed and Cancelled orders are final so invoices, commissions, and logs stay intact."""
	before = order.get_doc_before_save()
	if before and before.workflow_state in ("Closed", "Cancelled"):
		frappe.throw(
			_("Order {0} is {1} and can no longer be changed.").format(
				order.order_id or order.name, _(before.workflow_state)
			)
		)


def guard_identity_fields(order):
	"""Reject post-insert modifications to server-assigned order and batch identifiers."""
	if order.is_new() or order.flags.get(BATCH_UNIT_FLAG):
		return
	before = _get_before(order)
	if not before:
		return
	for field in IDENTITY_FIELDS:
		if (order.get(field) or "") != (before.get(field) or ""):
			frappe.throw(_("Order identity fields cannot be modified."), frappe.PermissionError)
	if cint(order.total_units) != cint(before.total_units):
		frappe.throw(_("Order identity fields cannot be modified."), frappe.PermissionError)


def guard_sales_invoice_edit(order):
	"""Block manual sales_invoice changes by non-billing roles and require a submitted matching invoice."""
	if order.is_new() or not order.has_value_changed("sales_invoice") or order.flags.ignore_permissions:
		return
	if not (set(frappe.get_roles()) & BILLING_ROLES):
		frappe.throw(_("Only billing roles can link a Sales Invoice."), frappe.PermissionError)
	if order.sales_invoice and not is_valid_sales_invoice(order):
		frappe.throw(
			_("Sales Invoice {0} must be submitted and belong to customer {1}.").format(
				order.sales_invoice, order.customer
			)
		)


def guard_technician_restricted_fields(order):
	"""Keep a Maintenance User off the customer and the linked documents.

	Charges and part rates need no check here: they are at permission level 1, which a
	Maintenance User cannot write, so Frappe resets them before validation.
	"""
	if order.is_new() or not is_technician_only():
		return
	before = _get_before(order)
	if not before:
		return

	for field in ("customer", "sales_invoice", "delivery_note", "delivery_trip", "material_request"):
		if (order.get(field) or "") != (before.get(field) or ""):
			frappe.throw(
				_("Only a Maintenance Manager or Sales User can change the customer or linked documents."),
				frappe.PermissionError,
			)


def guard_technician_fields(order):
	"""Commission follows the technicians, so nobody changes them without a record.

	The accepted technician is set by Accept and cleared by Release, both later in
	validation; a caller never sets it. The assistant is the accepted technician's
	choice, or a manager's; Frappe's change log records who changed it.
	"""
	if order.is_new():
		return
	before = _get_before(order)
	if not before:
		return

	for field in ("accepted_technician", "accepted_at"):
		if str(order.get(field) or "") != str(before.get(field) or ""):
			frappe.throw(_("Use Accept or Release to change the technician."), frappe.PermissionError)

	if (order.assistant_technician or "") != (
		before.assistant_technician or ""
	) and not _may_change_assistant(before):
		frappe.throw(
			_("Only the accepted technician or a Maintenance Manager can change the assistant technician."),
			frappe.PermissionError,
		)


def _may_change_assistant(before):
	if set(frappe.get_roles()) & {"Maintenance Manager", "System Manager"}:
		return True
	return bool(before.accepted_technician) and get_employee_for_user() == before.accepted_technician


def enforce_portal_restrictions(order):
	"""Force front-desk charges and zero part rates when a website customer saves an order."""
	if not is_website_customer():
		return
	if not get_website_customer():
		frappe.throw(_("Not permitted"), frappe.PermissionError)
	order.front_desk_charge = frappe.db.get_single_value("Overhaul Settings", "front_desk_charge") or 0
	for row in order.get("items") or []:
		row.rate = 0
