from unittest.mock import patch

import frappe
from frappe.email.doctype.notification.notification import get_notification_templates

from overhaul.overhaul import notifications
from overhaul.setup.install import ensure_notifications, notification_templates_path
from overhaul.tests.utils import (
	OverhaulTestCase,
	complete_repair,
	log_work,
	make_customer,
	make_order,
	make_technician,
	make_user,
	transition,
)

STAGE_NOTIFICATIONS = {
	"Overhaul Order Queued": "Open",
	"Overhaul Order Accepted": "In Repair",
	"Overhaul Order Work Completed": "Repaired",
	"Overhaul Order Ready to Bill": "Ready to Bill",
	"Overhaul Order Ready for Delivery": "Waiting For Delivery",
	"Overhaul Order Out for Delivery": "Sent for Delivery",
	"Overhaul Order Delivered": "Delivered",
	"Overhaul Order Closed": "Closed",
	"Overhaul Order Cancelled": "Cancelled",
}


class TestNotifications(OverhaulTestCase):
	def setUp(self):
		frappe.db.set_single_value("Push Notification Settings", "enable_push_notification_relay", 0)
		frappe.db.set_single_value("Overhaul Settings", "enable_push_notifications", 1)
		self.in_house, self.in_house_employee = make_technician(
			"notifications.inhouse@example.com", service_mode="In-House"
		)
		self.on_site, _ = make_technician("notifications.onsite@example.com", service_mode="On-Site")

	def test_shipped_notifications_escaping_and_migrate(self):
		for name, state in STAGE_NOTIFICATIONS.items():
			notification = frappe.get_doc("Notification", name)
			self.assertTrue(notification.enabled and not notification.is_standard, name)
			self.assertIn(f'"{state}"', notification.condition, name)
			roles = {row.receiver_by_role for row in notification.recipients}
			self.assertLessEqual({"Maintenance Manager", "Sales User"}, roles, name)

		for template in shipped_templates():
			if template["channel"] in ("SMS", "Email"):
				self.assertFalse(template["enabled"], template["name"])
				self.assertNotIn("{{ doc.name }}", template["message"], template["name"])
			if template["channel"] == "Email":
				self.assertNotIn("{{ doc.order_id }}", template["message"], template["name"])
			if template["name"] == "Overhaul Order Accepted":
				self.assertIn("| e", template["subject"])

		sms_name = "Overhaul Order Customer SMS - Closed"
		frappe.db.set_value("Notification", sms_name, "message", "Edited by the business")
		frappe.delete_doc(
			"Notification", "Overhaul Order Customer Email - Closed", force=True, ignore_permissions=True
		)
		ensure_notifications()
		self.assertEqual(frappe.db.get_value("Notification", sms_name, "message"), "Edited by the business")
		self.assertTrue(frappe.db.exists("Notification", "Overhaul Order Customer Email - Closed"))

	def test_announcements_bell_and_push_relay(self):
		sales = make_user("notifications.sales@example.com", roles=("Sales User",))
		order = complete_repair(make_order(), self.in_house)
		self.assertTrue(
			frappe.db.exists(
				"Notification Log",
				{"for_user": sales, "document_type": "Overhaul Order", "document_name": order.name},
			)
		)

		queued = make_order()
		transition(queued, "Submit to Queue", "Administrator")
		pending = [
			fn
			for fn in frappe.db.after_commit._functions
			if getattr(fn, "func", None) is notifications.announce_new_job and fn.args[0] == queued.name
		]
		self.assertEqual(len(pending), 1)

		with patch.object(notifications, "enqueue_create_notification") as bell:
			notifications.announce_new_job(queued.name)
		self.assertIn(self.in_house, bell.call_args.args[0])
		self.assertNotIn(self.on_site, bell.call_args.args[0])

		claimed = transition(queued, "Accept Order", self.in_house)
		with patch.object(notifications, "enqueue_create_notification") as bell:
			notifications.announce_new_job(claimed.name)
		bell.assert_not_called()

		todo = {
			"reference_type": "Overhaul Order",
			"reference_name": claimed.name,
			"allocated_to": self.in_house,
		}
		self.assertEqual(frappe.db.get_value("ToDo", todo, "status"), "Open")
		transition(claimed, "Cancel", "Administrator")
		self.assertTrue(
			frappe.db.exists(
				"Notification Log",
				{
					"for_user": self.in_house,
					"document_name": claimed.name,
					"subject": f"{claimed.name} cancelled",
				},
			)
		)
		frappe.db.after_commit.run()
		self.assertEqual(frappe.db.get_value("ToDo", todo, "status"), "Closed")

		with patch.object(notifications, "enqueue_create_notification", side_effect=RuntimeError("down")):
			notifications.announce_new_job(queued.name)

		frappe.db.set_single_value("Push Notification Settings", "enable_push_notification_relay", 1)
		with patch(
			"frappe.push_notification.PushNotification.send_notification_to_user", return_value=True
		) as send:
			frappe.get_doc(
				{
					"doctype": "Notification Log",
					"for_user": self.in_house,
					"type": "Alert",
					"document_type": "Overhaul Order",
					"document_name": queued.name,
					"subject": "<b>Ready</b> to bill",
				}
			).insert(ignore_permissions=True)
			self.assertEqual(send.call_args.args[:2], (self.in_house, "Ready to bill"))
			frappe.db.set_single_value("Overhaul Settings", "enable_push_notifications", 0)
			self.assertEqual(notifications.send_push([self.in_house], "t", "b", "/app/x"), 0)

	def test_sms_queue_gateway_and_customer_lifecycle(self):
		frappe.db.set_value("Employee", self.in_house_employee, "cell_number", "98-0000-0001")
		frappe.db.set_single_value("SMS Settings", "sms_gateway_url", "https://sms.example.com/send")

		with patch("frappe.enqueue") as enqueue, patch("requests.get") as get, patch("requests.post") as post:
			self.assertTrue(notifications.send_sms(["9800000001", "9800000001", None], "<b>OH1</b> ready"))
		self.assertEqual(enqueue.call_args.kwargs["numbers"], ["9800000001"])
		self.assertEqual(enqueue.call_args.kwargs["message"], "OH1 ready")
		get.assert_not_called()
		post.assert_not_called()

		with (
			patch("frappe.core.doctype.sms_settings.sms_settings.send_sms", side_effect=RuntimeError("down")),
			patch("frappe.log_error") as log_error,
		):
			notifications.deliver_sms(["9800000001"], "text")
		log_error.assert_called_once()

		enable_customer_notifications("SMS")
		# The number was changed on the Contact after the Customer's copy was made.
		customer = make_customer("_Test SMS Customer")
		set_primary_contact(customer, mobile_no="9800000099")
		frappe.db.set_value("Customer", customer, "mobile_no", "9800000011")
		sent = []
		with patch(
			"frappe.email.doctype.notification.notification.send_via_sms_gateway",
			side_effect=lambda receiver_list, msg: sent.append((list(receiver_list), msg)),
		):
			pickup = finish_and_close(
				make_order(customer=customer, pickup_from_customer=1, delivery_to_customer=1), self.in_house
			)
			onsite = transition(
				make_order(customer=customer, service_mode="On-Site", order_type="Service"),
				"Submit to Queue",
				"Administrator",
			)
			transition(onsite, "Cancel", "Administrator")

		messages = [msg for receivers, msg in sent if "9800000099" in receivers]
		self.assertEqual(len(messages), 5)
		self.assertFalse(any("9800000011" in receivers for receivers, _msg in sent))
		self.assertTrue(any(pickup.order_id in m and "is closed." in m for m in messages))
		self.assertTrue(any(onsite.order_id in m and "arrange a visit" in m for m in messages))

	def test_customer_email_follows_the_order(self):
		enable_customer_notifications("Email")
		customer = make_customer("_Test Email Customer")
		set_primary_contact(customer, email_id="customer.notify@example.com")
		frappe.db.set_value("Customer", customer, "email_id", "old.address@example.com")

		sent = []
		with patch("frappe.sendmail", side_effect=lambda **kwargs: sent.append(kwargs)):
			pickup = finish_and_close(
				make_order(customer=customer, pickup_from_customer=1, delivery_to_customer=1), self.in_house
			)

		self.assertEqual(pickup.customer_email, "customer.notify@example.com")
		self.assertEqual(len(sent), 3)
		self.assertTrue(all("customer.notify@example.com" in item["recipients"] for item in sent))
		self.assertTrue(any(f"Order {pickup.order_id} is closed" == item["subject"] for item in sent))


def set_primary_contact(customer, mobile_no=None, email_id=None):
	contact = frappe.get_doc(
		{
			"doctype": "Contact",
			"first_name": customer,
			"is_primary_contact": 1,
			"links": [{"link_doctype": "Customer", "link_name": customer}],
		}
	)
	if mobile_no:
		contact.add_phone(mobile_no, is_primary_mobile_no=True)
	if email_id:
		contact.add_email(email_id, is_primary=True)
	contact.insert(ignore_permissions=True)
	frappe.db.set_value("Customer", customer, "customer_primary_contact", contact.name)


def shipped_templates():
	return get_notification_templates(notification_templates_path())


def enable_customer_notifications(channel):
	for template in shipped_templates():
		if template["channel"] == channel:
			frappe.delete_doc("Notification", template["name"], force=True, ignore_permissions=True)
	ensure_notifications()
	frappe.db.set_value("Notification", {"channel": channel, "document_type": "Overhaul Order"}, "enabled", 1)


def finish_and_close(order, technician):
	from overhaul.overhaul.invoicing import create_sales_invoice

	order = transition(order, "Submit to Queue", "Administrator")
	order = transition(order, "Accept Order", technician)
	order = log_work(order, technician)
	order = transition(order, "Repair/Service Completed", technician)
	order = transition(order, "Proceed to Billing", "Administrator")
	inv = frappe.get_doc("Sales Invoice", create_sales_invoice(order.name))
	inv.submit()
	order.reload()
	if order.workflow_state == "Waiting For Delivery":
		order = transition(order, "Mark Delivered", "Administrator")
	return transition(order, "Close", "Administrator")
