"""What website customers may see and do.

A website customer is a Website User with ERPNext's Customer role, linked to a
Customer through that Customer's Portal Users table (ERPNext's own). They see and
file orders for that Customer only.
"""

import frappe
from frappe import _


def is_website_customer(user=None):
	user = user or frappe.session.user
	if user in ("Guest", "Administrator"):
		return False
	roles = set(frappe.get_roles(user))
	return "Customer" in roles and not (
		roles & {"System Manager", "Sales User", "Maintenance User", "Maintenance Manager"}
	)


def get_website_customer(user=None):
	"""The Customer whose Portal Users table lists the user, or None.

	A login acts for one Customer. If several Customers list the user, the oldest link
	wins, so the answer does not change between requests.
	"""
	user = user or frappe.session.user
	if not is_website_customer(user):
		return None
	return frappe.db.get_value(
		"Portal User", {"parenttype": "Customer", "user": user}, "parent", order_by="creation asc"
	)


def validate_customer_portal_users(doc, method=None):
	"""Website customers may not change who acts for a Customer; desk users decide that."""
	if not is_website_customer():
		return
	before = doc.get_doc_before_save()
	old = {row.user for row in before.portal_users} if before else set()
	if {row.user for row in doc.portal_users} != old:
		frappe.throw(_("Website access is given on the Customer by a Sales User."), frappe.PermissionError)


def set_website_order_defaults(doc, method=None):
	if not is_website_customer():
		return

	customer = get_website_customer()
	if not customer:
		frappe.throw(
			_(
				"This user is not linked to a Customer. A Sales User adds it in the Customer's Portal Users table."
			),
			frappe.PermissionError,
		)

	doc.intake_source = "Website"
	doc.front_desk_charge = frappe.db.get_single_value("Overhaul Settings", "front_desk_charge") or 0
	doc.service_charge = 0
	doc.accepted_technician_commission = 0
	doc.assistant_technician_commission = 0
	doc.accepted_technician = None
	doc.assistant_technician = None
	doc.sales_invoice = None
	doc.delivery_note = None
	doc.delivery_trip = None
	doc.shipment = None
	doc.material_request = None
	doc.delivered_at = None
	doc.followup_date = None
	doc.followup_completed = 0
	doc.workflow_state = "Draft"
	for row in doc.get("items") or []:
		row.rate = 0

	doc.customer = customer
	doc.customer_name = frappe.db.get_value("Customer", doc.customer, "customer_name")


@frappe.whitelist(methods=["GET", "POST"])
@frappe.validate_and_sanitize_search_inputs
def website_device_query(doctype: str, txt: str, searchfield: str, start: int, page_len: int, filters: dict):
	"""The website customer's registered devices, for linking on a service request."""
	customer = get_website_customer()
	if not customer:
		return []
	device = frappe.qb.DocType("Overhaul Customer Device")
	like = f"%{txt}%"
	return (
		frappe.qb.from_(device)
		.select(device.name, device.model_name, device.serial_number)
		.where(device.customer == customer)
		.where((device.name.like(like)) | (device.model_name.like(like)) | (device.serial_number.like(like)))
		.orderby(device.model_name)
		.limit(page_len)
		.offset(start)
		.run()
	)


def _allowed_customers(user: str) -> set[str]:
	customer = get_website_customer(user)
	return {customer} if customer else set()


def address_permission_query(user=None):
	"""Row-level lock on Address for website customers."""
	user = user or frappe.session.user
	if not user or user == "Administrator" or "Maintenance Manager" in frappe.get_roles(user):
		return ""
	if not is_website_customer(user):
		return ""

	allowed = _allowed_customers(user)
	escaped_user = frappe.db.escape(user)
	if not allowed:
		return f"`tabAddress`.owner = {escaped_user}"

	escaped_customers = ", ".join(frappe.db.escape(c) for c in sorted(allowed))
	return (
		f"(`tabAddress`.owner = {escaped_user} or exists ("
		f"select 1 from `tabDynamic Link` dl "
		f"where dl.parenttype = 'Address' and dl.parent = `tabAddress`.name "
		f"and dl.link_doctype = 'Customer' and dl.link_name in ({escaped_customers})))"
	)


def address_has_permission(doc, ptype="read", user=None):
	"""Single-document permission check for Address."""
	user = user or frappe.session.user
	if not user or user == "Administrator" or "Maintenance Manager" in frappe.get_roles(user):
		return True
	if not is_website_customer(user):
		return True

	allowed = _allowed_customers(user)
	if ptype in ("create", "write"):
		for link in doc.get("links") or []:
			if link.get("link_doctype") != "Customer" or link.get("link_name") not in allowed:
				return False
		if ptype == "create":
			return True

	saved_owner = frappe.db.get_value("Address", doc.name, "owner") if doc.name else doc.owner
	if saved_owner == user:
		return True

	if not allowed or not doc.name:
		return False

	return bool(
		frappe.db.exists(
			"Dynamic Link",
			{
				"parenttype": "Address",
				"parent": doc.name,
				"link_doctype": "Customer",
				"link_name": ("in", sorted(allowed)),
			},
		)
	)


def customer_permission_query(user=None):
	"""Row-level lock on Customer: a website customer sees only their own Customer.

	As a permission_query_conditions hook the other rows are excluded in SQL.
	"""
	user = user or frappe.session.user
	if not is_website_customer(user):
		return ""

	own = get_website_customer(user)
	return f"`tabCustomer`.name = {frappe.db.escape(own)}" if own else "1=0"


def customer_has_permission(doc, ptype, user=None):
	"""Same rule for single-document access, which the query hook does not cover."""
	user = user or frappe.session.user
	if not is_website_customer(user):
		return True
	if ptype in ("create", "write"):
		return False
	own = get_website_customer(user)
	return bool(own and doc.name == own)


def is_technician_only(user=None):
	"""A technician without front desk, manager, or admin duties."""
	roles = set(frappe.get_roles(user or frappe.session.user))
	return "Maintenance User" in roles and not roles & {
		"System Manager",
		"Sales User",
		"Maintenance Manager",
	}


def _technician_scope(user):
	"""(employee, service modes set) for a technician-only user."""
	from overhaul.overhaul.technician import get_employee_for_user, get_technician_service_modes

	employee = get_employee_for_user(user)
	modes = get_technician_service_modes(employee) if employee else set()
	return employee, modes


def order_permission_query(user):
	if not user:
		user = frappe.session.user
	if user == "Administrator" or "Maintenance Manager" in frappe.get_roles(user):
		return ""
	if is_technician_only(user):
		# Their own jobs, plus unclaimed open jobs they are allowed to take.
		employee, modes = _technician_scope(user)
		if not employee:
			return "1=0"
		emp = frappe.db.escape(employee)
		if modes:
			modes_list = ", ".join(frappe.db.escape(m) for m in sorted(modes))
			open_jobs = (
				f"(`tabOverhaul Order`.workflow_state = 'Open' and ifnull(`tabOverhaul Order`.accepted_technician, '') = ''"
				f" and `tabOverhaul Order`.service_mode in ({modes_list}))"
			)
			return (
				f"(`tabOverhaul Order`.accepted_technician = {emp}"
				f" or `tabOverhaul Order`.assistant_technician = {emp} or {open_jobs})"
			)
		else:
			return (
				f"(`tabOverhaul Order`.accepted_technician = {emp}"
				f" or `tabOverhaul Order`.assistant_technician = {emp})"
			)
	if not is_website_customer(user):
		return ""
	customer = get_website_customer(user)
	if not customer:
		return "1=0"
	customer = frappe.db.escape(customer)
	return f"`tabOverhaul Order`.customer = {customer}"


def order_has_permission(doc, ptype="read", user=None):
	"""Single-document permission check for Overhaul Order."""
	user = user or frappe.session.user
	if is_technician_only(user) and ptype != "create":
		from overhaul.overhaul.technician import handles_service_mode

		employee, mode = _technician_scope(user)
		if not employee:
			return False
		# Judge by the saved order: accepting changes the state before the technician is set.
		fields = ("workflow_state", "accepted_technician", "assistant_technician", "service_mode")
		saved = frappe.db.get_value("Overhaul Order", doc.name, fields, as_dict=True) if doc.name else None
		order = saved or frappe._dict({field: doc.get(field) for field in fields})
		if employee in (order.accepted_technician, order.assistant_technician):
			return True
		return (
			order.workflow_state == "Open"
			and not order.accepted_technician
			and handles_service_mode(mode, order.service_mode)
		)
	if not is_website_customer(user):
		return True
	if ptype == "create":
		return True
	customer = get_website_customer(user)
	if not customer:
		return False
	saved = frappe.db.get_value("Overhaul Order", doc.name, "customer", as_dict=True) if doc.name else None
	target = saved or doc
	return customer == target.customer


def device_permission_query(user=None):
	"""Row-level lock on Overhaul Customer Device for website customers."""
	user = user or frappe.session.user
	if user == "Administrator" or "Maintenance Manager" in frappe.get_roles(user):
		return ""
	if not is_website_customer(user):
		return ""
	customer = get_website_customer(user)
	if not customer:
		return "1=0"
	return f"`tabOverhaul Customer Device`.customer = {frappe.db.escape(customer)}"


def device_has_permission(doc, ptype="read", user=None):
	"""Single-document permission check for Overhaul Customer Device."""
	user = user or frappe.session.user
	if not is_website_customer(user):
		return True
	if ptype == "create":
		return True
	customer = get_website_customer(user)
	if not customer:
		return False
	saved_customer = (
		frappe.db.get_value("Overhaul Customer Device", doc.name, "customer") if doc.name else doc.customer
	)
	return saved_customer == customer


def set_website_device_defaults(doc, method=None):
	"""Lock protected fields when a website customer registers a device."""
	if not is_website_customer() or doc.flags.ignore_permissions:
		return

	customer = get_website_customer()
	if not customer:
		frappe.throw(
			_(
				"This user is not linked to a Customer. A Sales User adds it in the Customer's Portal Users table."
			),
			frappe.PermissionError,
		)

	doc.customer = customer
	doc.has_warranty = 0
	doc.warranty_expiry_date = None
	doc.purchase_date = None
	doc.purchase_year = 0
	doc.sales_invoice = None
	doc.delivery_note = None
	doc.next_followup_date = None
	doc.last_followup_date = None


def limit_order_web_form(context):
	"""An order opened in a Web Form shows only the form's own fields.

	Frappe embeds the whole document for logged-in users, including fields the
	user may not read; for guests it already keeps only the form's fields.
	"""
	if context.get("reference_doctype") != "Overhaul Order" or not context.get("reference_doc"):
		return
	fields = {
		"name",
		"doctype",
		*(row.get("fieldname") for row in context.web_form_doc.get("web_form_fields")),
	}
	return {"reference_doc": {key: value for key, value in context.reference_doc.items() if key in fields}}
