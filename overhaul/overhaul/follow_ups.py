"""Follow-ups: after an order is delivered, and after a serviceable device is sold."""

import frappe
from frappe import _
from frappe.contacts.doctype.address.address import get_default_address
from frappe.utils import add_days, cint, escape_html, getdate, nowdate

from overhaul.overhaul.customer_contact import get_customer_contact_details
from overhaul.overhaul.permissions import is_website_customer
from overhaul.overhaul.pricing import get_device_billing_context


def is_followup_enabled():
	return bool(cint(frappe.db.get_single_value("Overhaul Settings", "enable_followup")))


def process_delivered_order_followups():
	"""Find delivered orders reaching post-delivery threshold and trigger follow-up."""
	if not is_followup_enabled():
		return

	days = cint(frappe.db.get_single_value("Overhaul Settings", "followup_days") or 7)
	cutoff_date = add_days(nowdate(), -days)

	orders = frappe.db.sql(
		"""
		SELECT name, customer, customer_name, order_id, delivered_at, modified
		FROM `tabOverhaul Order`
		WHERE workflow_state IN ('Delivered', 'Closed')
		  AND (followup_completed = 0 OR followup_completed IS NULL)
		  AND (
		      (delivered_at IS NOT NULL AND DATE(delivered_at) <= %(cutoff)s)
		      OR (delivered_at IS NULL AND DATE(modified) <= %(cutoff)s)
		  )
		LIMIT 100
		""",
		{"cutoff": cutoff_date},
		as_dict=True,
	)

	for o in orders:
		sp = "overhaul_delivered_followup"
		frappe.db.savepoint(sp)
		try:
			_trigger_followup_for_order(o, days=days)
			frappe.db.release_savepoint(sp)
		except Exception:
			frappe.db.rollback(save_point=sp)
			frappe.log_error(
				title="Delivered order follow-up failed",
				reference_doctype="Overhaul Order",
				reference_name=o.get("name"),
			)


def _trigger_followup_for_order(order_dict, days=7):
	"""Comment on the order and give the follow-up call to a user as a to-do."""
	order_name = order_dict["name"]
	order_id = order_dict.get("order_id") or order_name
	customer = escape_html(
		str(order_dict.get("customer_name") or order_dict.get("customer") or _("Customer"))
	)

	custom_note = frappe.db.get_single_value("Overhaul Settings", "followup_note")
	if custom_note:
		comment_text = _("<b>Customer follow-up due {0} days after delivery</b><br>{1}").format(
			days, custom_note
		)
	else:
		comment_text = _(
			"<b>{0}-Day Customer Follow-Up Due</b><br>"
			"{0} days have passed since delivery. Contact {1} to check that the device "
			"works well and they are happy with the service."
		).format(days, customer)

	order_doc = frappe.get_doc("Overhaul Order", order_name)
	order_doc.add_comment("Comment", text=comment_text)

	assignee = _get_followup_assignee(order_doc)
	if assignee and not frappe.db.exists(
		"ToDo", {"reference_type": "Overhaul Order", "reference_name": order_name, "status": "Open"}
	):
		todo = frappe.new_doc("ToDo")
		todo.allocated_to = assignee
		todo.reference_type = "Overhaul Order"
		todo.reference_name = order_name
		todo.description = _("Post-Delivery Check for {0} (Order: {1})").format(customer, order_id)
		todo.priority = "Medium"
		todo.insert(ignore_permissions=True)

	order_doc.db_set("followup_completed", 1)
	order_doc.db_set("followup_date", nowdate())


def _first_enabled_user_with_role(roles):
	for role in roles:
		users = frappe.get_all(
			"Has Role",
			filters={"role": role, "parenttype": "User"},
			pluck="parent",
			limit=20,
		)
		for user in users:
			if user not in ("Administrator", "Guest") and frappe.db.get_value("User", user, "enabled"):
				return user
	return None


def _get_followup_assignee(order_doc):
	"""The enabled user who makes the follow-up call."""
	role = frappe.db.get_single_value("Overhaul Settings", "followup_role") or "Maintenance Manager"

	# 1. Order owner / creator if enabled and holding the target role
	if (
		order_doc.owner
		and order_doc.owner != "Administrator"
		and frappe.db.get_value("User", order_doc.owner, "enabled")
		and role in frappe.get_roles(order_doc.owner)
	):
		return order_doc.owner

	# 2. Fall back to any enabled user with the target role
	assignee = _first_enabled_user_with_role((role,))
	if assignee:
		return assignee

	if order_doc.owner and frappe.db.get_value("User", order_doc.owner, "enabled"):
		return order_doc.owner
	return "Administrator"


def process_device_followups():
	"""Daily: follow up on sold devices whose Next Follow-Up Date has come."""
	today = nowdate()

	due_devices = frappe.db.sql(
		"""
		SELECT name, customer, device_type, model_name, serial_number,
		       purchase_date, next_followup_date
		FROM `tabOverhaul Customer Device`
		WHERE next_followup_date <= %(today)s
		  AND followup_status = 'Pending'
		LIMIT 100
		""",
		{"today": today},
		as_dict=True,
	)

	for dev in due_devices:
		sp = "overhaul_sales_followup"
		frappe.db.savepoint(sp)
		try:
			_execute_followup_for_device(dev)
			frappe.db.release_savepoint(sp)
		except Exception:
			frappe.db.rollback(save_point=sp)
			frappe.log_error(
				title="Device follow-up failed",
				reference_doctype="Overhaul Customer Device",
				reference_name=dev.get("name"),
			)


def _execute_followup_for_device(dev_dict):
	"""Execute the configured follow-up action (Notification, Phone Call Task, or Both) for a device."""
	device_name = dev_dict["name"]
	item_group = dev_dict.get("device_type")
	customer = dev_dict.get("customer")
	model = dev_dict.get("model_name") or dev_dict.get("device_type") or _("Equipment")
	serial = dev_dict.get("serial_number") or ""
	purchase_date = dev_dict.get("purchase_date") or ""

	# Fetch customer details
	cust_name = frappe.db.get_value("Customer", customer, "customer_name") or customer
	cust_phone = get_customer_contact_details(customer).get("mobile_no") or ""

	# Fetch action configured on Item Group (defaults to 'Both')
	action = "Both"
	if item_group:
		action = frappe.db.get_value("Item Group", item_group, "overhaul_followup_action") or "Both"

	# 1. Customer Automated Notification
	if action in ("Automated Customer Notification", "Both"):
		_send_customer_notification(customer, cust_name, model, serial, purchase_date)

	# 2. Front Desk Phone Call Task (ToDo)
	if action in ("Front Desk Call Task", "Both"):
		_create_front_desk_call_todo(device_name, cust_name, cust_phone, model, serial, purchase_date)

	# 3. Mark device status
	frappe.db.set_value(
		"Overhaul Customer Device",
		device_name,
		{
			"followup_status": "Followed Up",
			"last_followup_date": nowdate(),
		},
	)


def _send_customer_notification(customer, customer_name, model, serial, purchase_date):
	"""Send automated customer reminder for seasonal service/checkup."""
	subject = _("Routine Maintenance Check-In: {0}").format(model)
	message = _(
		"Hi {0},<br><br>"
		"It has been several months since your purchase of <b>{1}</b> (Serial: {2}). "
		"To keep your device running well, our service team is available "
		"for routine preventative servicing, filter cleaning, and diagnostics.<br><br>"
		"Please reply to this notification or contact our service counter to schedule an on-site visit."
	).format(escape_html(str(customer_name)), escape_html(str(model)), escape_html(str(serial)))

	# Create a system Notification Log if customer user exists, or post communication
	user = frappe.db.get_value("Portal User", {"parent": customer}, "user")
	if not user:
		user = frappe.db.get_value(
			"User", {"email": frappe.db.get_value("Customer", customer, "email_id")}, "name"
		)

	if user and frappe.db.exists("DocType", "Notification Log"):
		notif = frappe.new_doc("Notification Log")
		notif.subject = subject
		notif.email_content = message
		notif.for_user = user
		notif.type = "Alert"
		notif.insert(ignore_permissions=True)


def _create_front_desk_call_todo(device_name, customer_name, customer_phone, model, serial, purchase_date):
	"""Assign a call task to Front Desk to follow up with the customer."""
	if frappe.db.exists(
		"ToDo",
		{"reference_type": "Overhaul Customer Device", "reference_name": device_name, "status": "Open"},
	):
		return

	assignee = _get_front_desk_assignee()

	phone_str = f" ({customer_phone})" if customer_phone else ""
	description = _(
		"Post-Sales Check-in: Call {0}{1} regarding {2} (S/N: {3}) sold on {4} "
		"to check satisfaction and offer routine seasonal servicing."
	).format(customer_name, phone_str, model, serial, purchase_date)

	todo = frappe.new_doc("ToDo")
	todo.allocated_to = assignee
	todo.reference_type = "Overhaul Customer Device"
	todo.reference_name = device_name
	todo.description = description
	todo.priority = "Medium"
	todo.insert(ignore_permissions=True)


def _get_front_desk_assignee():
	"""The user who makes the follow-up call: a Sales User (front desk), else a Maintenance Manager."""
	return (
		_first_enabled_user_with_role(("Sales User", "Maintenance Manager", "System Manager"))
		or "Administrator"
	)


@frappe.whitelist(methods=["POST"])
def book_on_site_service(device_name: str) -> dict:
	"""Create a service order for a registered customer device."""
	if is_website_customer():
		frappe.throw(_("Not permitted"), frappe.PermissionError)
	frappe.has_permission("Overhaul Order", "create", throw=True)
	device = frappe.get_doc("Overhaul Customer Device", device_name)
	device.check_permission("read")

	service_mode = "On-Site"
	if device.device_type:
		service_mode = (
			frappe.db.get_value("Item Group", device.device_type, "overhaul_default_service_mode")
			or service_mode
		)

	address = get_default_address("Customer", device.customer)
	if not address:
		frappe.throw(_("Add an address for customer {0} before booking a service").format(device.customer))

	if not device.device_type:
		frappe.throw(_("Device {0} has no Device Type configured").format(device.name))

	ctx = get_device_billing_context(
		frappe._dict(device_type=device.device_type, order_type="Service", service_charge=0)
	)
	if not ctx.get("billing_item"):
		frappe.throw(_("No active service is configured for device type {0}").format(device.device_type))

	order = frappe.new_doc("Overhaul Order")
	order.update(
		{
			"customer": device.customer,
			"customer_device": device.name,
			"device_type": device.device_type,
			"order_type": "Service",
			"service_mode": service_mode,
			"customer_address": address,
			"delivery_to_customer": 1 if service_mode == "In-House" else 0,
			"issue_description": _("Routine maintenance for serial {0}").format(device.serial_number or "-"),
		}
	)
	order.insert()

	device.db_set("followup_status", "Service Booked")
	for todo in frappe.get_all(
		"ToDo",
		filters={"reference_type": device.doctype, "reference_name": device.name, "status": "Open"},
		pluck="name",
	):
		frappe.db.set_value("ToDo", todo, "status", "Closed")

	return {"order_name": order.name}
