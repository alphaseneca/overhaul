from contextlib import contextmanager

import frappe
from frappe import _


def has_app_permission():
	"""Show the Overhaul tile to Sales User, Maintenance User and Maintenance Manager, never to customers."""
	if frappe.session.user == "Administrator":
		return True
	if not set(frappe.get_roles()) & {"Sales User", "Maintenance User", "Maintenance Manager"}:
		return False
	return bool(frappe.has_permission("Overhaul Order", "read"))


def validate_order_links(doc, method=None):
	"""Submitting a document that names an Overhaul Order moves that order along.

	`overhaul_order` is read-only in the form only, so the API could name any order:
	each newly named one must be an order the user may change, and every linked order
	must belong to the document's customer even if `customer` was changed later.
	"""
	new_links = _new_order_links(doc)
	customer = doc.get("customer")
	for name in _order_links(doc):
		if name in new_links:
			frappe.has_permission("Overhaul Order", "write", name, throw=True)
		if customer and customer != frappe.db.get_value("Overhaul Order", name, "customer"):
			frappe.throw(_("Order {0} belongs to another customer.").format(name), frappe.PermissionError)


def _new_order_links(doc):
	before = doc.get_doc_before_save()
	return _order_links(doc) - (_order_links(before) if before else set())


def _order_links(doc):
	rows = [doc, *(row for table in doc.meta.get_table_fields() for row in doc.get(table.fieldname))]
	return {row.get("overhaul_order") for row in rows if row.get("overhaul_order")}


def get_active_company():
	"""The company that bills Overhaul work: the user's or the site's default."""
	import erpnext

	company = erpnext.get_default_company()
	if not company:
		frappe.throw(_("Set a default company in Global Defaults first."))
	return company


@contextmanager
def as_administrator():
	"""Act as Administrator for one step the caller is already authorised for.

	Only ``session.user`` is swapped, as Frappe's web forms do: ``frappe.set_user``
	would replace the session id and log the caller out.
	"""
	user = frappe.session.user
	frappe.session.user = "Administrator"
	frappe.local.user_perms = None
	frappe.local.role_permissions = {}
	try:
		yield user
	finally:
		frappe.session.user = user
		frappe.local.user_perms = None
		frappe.local.role_permissions = {}
