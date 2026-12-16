import frappe

from overhaul.overhaul import portal
from overhaul.tests.utils import (
	OverhaulTestCase,
	complete_repair,
	make_customer,
	make_order,
	make_technician,
	make_user,
)


class TestMyAccountPages(OverhaulTestCase):
	def setUp(self):
		self.website_user = make_user(
			"portal.website@example.com", roles=["Customer"], user_type="Website User"
		)
		self.customer = make_customer("_Test Website Customer", customer_type="Company")
		doc = frappe.get_doc("Customer", self.customer)
		if not any(row.user == self.website_user for row in doc.portal_users):
			doc.append("portal_users", {"user": self.website_user})
			doc.save()
		self.tech, _ = make_technician("portal.tech@example.com")

	def as_website_user(self):
		frappe.set_user(self.website_user)
		return portal.require_customer()

	def test_portal_access_scoping_and_summary(self):
		frappe.set_user(make_user("portal.stranger@example.com", user_type="Website User"))
		try:
			self.assertRaises(frappe.PermissionError, portal.require_customer)
		finally:
			frappe.set_user("Administrator")

		own = make_order(customer=self.customer)
		other = make_order(customer=make_customer())
		customer = self.as_website_user()
		names = {o.name for o in portal.list_orders(customer)}
		self.assertIn(own.name, names)
		self.assertNotIn(other.name, names)
		self.assertRaises(frappe.PermissionError, portal.get_order, customer, other.name)
		self.assertEqual(
			(portal.account_summary(customer)["billed"], portal.account_summary(customer)["outstanding"]),
			(0, 0),
		)

	def test_cost_is_hidden_until_ready_to_bill(self):
		order = make_order(customer=self.customer)
		customer = self.as_website_user()
		detail = portal.get_order(customer, order.name)
		self.assertFalse(detail.costed)
		self.assertIsNone(detail.total_amount)
		self.assertIsNone(portal.list_orders(customer)[0].total_amount)
		self.assertEqual(detail.stage, "Received")

		frappe.set_user("Administrator")
		complete_repair(order, self.tech)
		detail = portal.get_order(self.as_website_user(), order.name)
		self.assertTrue(detail.costed)
		self.assertEqual(detail.stage, "Ready")
		self.assertEqual(
			detail.total_amount, frappe.db.get_value("Overhaul Order", order.name, "total_amount")
		)
		self.assertNotIn("accepted_technician", detail)

	def test_pages_render_and_escape_xss(self):
		from frappe.website.serve import get_response_content

		order = make_order(
			customer=self.customer,
			serial_no='"><svg onload=alert(1)>',
			issue_description='<script>alert("xss")</script>',
		)
		self.as_website_user()
		list_html = get_response_content("service-orders")
		self.assertIn(order.order_id, list_html)
		self.assertIn('href="/repair-order/new"', list_html)
		self.assertNotIn("<svg onload", list_html)

		frappe.form_dict.order = order.name
		try:
			detail_html = get_response_content("service-orders")
		finally:
			frappe.form_dict.pop("order", None)
		self.assertNotIn("<script>alert", detail_html)
		self.assertNotIn("<svg onload", detail_html)

		self.assertIn("My Devices", get_response_content("my-devices"))
		self.assertIn("Outstanding", get_response_content("account-summary"))

		frappe.set_user("Administrator")
		for print_format in ("Overhaul Service Receipt", "Overhaul Device Sticker"):
			html = frappe.get_print("Overhaul Order", order.name, print_format=print_format)
			self.assertNotIn("<script>alert", html, print_format)
			self.assertNotIn("<svg onload", html, print_format)
