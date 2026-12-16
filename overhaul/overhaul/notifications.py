"""Order notifications.

Every stage change of an order is announced by Frappe **Notification** records,
created from `overhaul/setup/notification_templates` and edited in the desk:

- desk bell messages to users with a role: Maintenance Manager (workshop
  manager), Sales User (front desk), Accounts User (billing), Stock User and
  Delivery User (dispatch);
- SMS and email to the order's customer (shipped disabled; enable them once
  SMS Settings or an outgoing Email Account is set up).

This module adds what a Notification cannot express, and phone push:

- a new job goes to every technician who can take it: users with the
  Maintenance User role whose Employee is in the In-House Technicians or
  On-Site Technicians group matching the order. They get the desk bell and,
  when SMS Settings are set up, an SMS;
- every Overhaul Order notification that reaches someone's bell is also pushed
  to their phone through Frappe's push relay.
"""

from functools import partial

import frappe
from frappe import _
from frappe.desk.doctype.notification_log.notification_log import enqueue_create_notification
from frappe.utils import get_url_to_form, strip_html

QUEUE_STATE = "Open"
PUSH_PROJECT = "overhaul"


def on_order_update(doc, method=None):
	"""Announce a newly queued job after commit, so it reflects the saved order."""
	before = doc.get_doc_before_save()
	if doc.workflow_state != QUEUE_STATE or (before and before.workflow_state == QUEUE_STATE):
		return
	frappe.db.after_commit.add(partial(announce_new_job, doc.name))


def announce_new_job(order_name: str) -> None:
	"""Tell every compatible technician about an unclaimed job. Never raises."""
	try:
		order = frappe.get_doc("Overhaul Order", order_name)
		if order.workflow_state != QUEUE_STATE or order.accepted_technician:
			return

		from overhaul.overhaul.technician import get_compatible_technicians

		technicians = get_compatible_technicians(order)
		subject, message = _new_job_message(order)
		users = sorted({row.user_id for row in technicians if row.user_id})
		if users:
			enqueue_create_notification(
				users,
				{
					"type": "Alert",
					"document_type": order.doctype,
					"document_name": order.name,
					"subject": subject,
					"email_content": message,
				},
			)
		send_sms([row.cell_number for row in technicians], subject)
	except Exception:
		frappe.log_error(title=f"Overhaul new job notification failed for {order_name}")


def _new_job_message(order):
	device = order.device_description or order.device_type or _("Device")
	order_type = order.order_type or _("Repair")
	mode = order.service_mode or "In-House"
	subject = _("{0}: {1} ({2}) - {3}").format(order.name, order_type, mode, device)
	lines = [
		_("Order: {0}").format(order.name),
		_("Type: {0} ({1})").format(order_type, mode),
		_("Device: {0}").format(device),
		_("Priority: {0}").format(order.priority),
	]
	if order.pickup_from_customer:
		lines.append(_("Pickup: Required"))
	return subject, "<br>".join(frappe.utils.escape_html(line) for line in lines)


def push_notification_log(doc, method=None):
	"""Notification Log after_insert: push Overhaul Order notifications to the user's phone."""
	if doc.document_type != "Overhaul Order" or not doc.for_user:
		return
	send_push(
		[doc.for_user],
		strip_html(doc.subject or ""),
		strip_html(doc.email_content or ""),
		get_url_to_form(doc.document_type, doc.document_name),
	)


def send_push(users, title, body, link) -> int:
	"""Push to phones through the Frappe relay. Returns the number of users reached."""
	if not frappe.db.get_single_value("Overhaul Settings", "enable_push_notifications"):
		return 0
	from frappe.push_notification import PushNotification

	relay = PushNotification(PUSH_PROJECT)
	if not relay.is_enabled():
		return 0

	sent = 0
	for user in users:
		try:
			if relay.send_notification_to_user(user, title, body, link=link):
				sent += 1
		except Exception:
			frappe.log_error(title=f"Overhaul push to {user} failed")
	return sent


def sms_enabled() -> bool:
	"""True when a gateway is configured in SMS Settings or an SMS app provides the send_sms hook."""
	return bool(frappe.get_hooks("send_sms") or frappe.db.get_single_value("SMS Settings", "sms_gateway_url"))


def send_sms(numbers, message) -> bool:
	"""Queue an SMS so a slow or failing gateway never holds up anything else."""
	numbers = sorted({number for number in numbers if number})
	if not numbers or not sms_enabled():
		return False
	frappe.enqueue(
		"overhaul.overhaul.notifications.deliver_sms",
		queue="short",
		numbers=numbers,
		message=strip_html(message),
		enqueue_after_commit=True,
	)
	return True


def deliver_sms(numbers, message) -> None:
	from frappe.core.doctype.sms_settings.sms_settings import send_sms as frappe_send_sms

	try:
		frappe_send_sms(numbers, message, success_msg=False)
	except Exception:
		frappe.log_error(title="Overhaul SMS failed")
