import frappe

from overhaul.overhaul.parts import create_material_request, create_stock_entry, get_item_rate
from overhaul.overhaul.queries import parts_item_query
from overhaul.tests.utils import (
	PART_ITEM,
	PART_RATE,
	SERVICE_ITEM,
	OverhaulTestCase,
	make_order,
	make_technician,
	make_user,
	receive_stock,
	set_parts_rate,
	stores_warehouse,
	transition,
)


class TestParts(OverhaulTestCase):
	def setUp(self):
		self.tech, _ = make_technician("parts.tech@example.com")
		self.storekeeper = make_user("parts.stores@example.com", roles=["Stock User"])

	def _claimed_order(self, action):
		order = make_order()
		order.append("items", {"stock_action": action, "item_code": PART_ITEM, "qty": 1})
		order.save()
		order = transition(order, "Submit to Queue", "Administrator")
		return transition(order, "Accept Order", self.tech)

	def test_parts_pricing_warehouse_freezing_and_query(self):
		order = make_order()
		order.append("items", {"stock_action": "Request Material", "item_code": PART_ITEM, "qty": 2})
		order.save()
		self.assertEqual(order.items[0].rate, PART_RATE)
		self.assertEqual(order.items[0].warehouse, stores_warehouse())
		self.assertNotEqual(get_item_rate(PART_ITEM), frappe.db.get_value("Item", PART_ITEM, "standard_rate"))
		self.assertEqual(get_item_rate(SERVICE_ITEM), 0)

		set_parts_rate(PART_ITEM, 999)
		order.reload()
		order.save()
		self.assertEqual(order.items[0].rate, PART_RATE)
		self.assertEqual(order.parts_total, 2 * PART_RATE)

		frappe.set_user(self.tech)
		try:
			rows = parts_item_query("Item", PART_ITEM, "name", 0, 5, {})
		finally:
			frappe.set_user("Administrator")
		self.assertTrue(rows)
		self.assertTrue(all(len(row) == 3 for row in rows))

	def test_technician_material_request_and_cancel_recreate(self):
		order = self._claimed_order("Request Material")
		frappe.set_user(self.tech)
		try:
			self.assertFalse(frappe.has_permission("Material Request", "create"))
			request = create_material_request(order.name)
			self.assertEqual(frappe.session.user, self.tech)
			self.assertEqual(create_material_request(order.name), request)
		finally:
			frappe.set_user("Administrator")

		self.assertEqual(frappe.db.get_value("Material Request", request, "overhaul_order"), order.name)
		self.assertEqual(frappe.db.get_value("Material Request", request, "owner"), self.tech)

		mr = frappe.get_doc("Material Request", request)
		mr.submit()
		mr.cancel()
		order.reload()
		self.assertIsNone(order.material_request)

		frappe.set_user(self.tech)
		try:
			replacement = create_material_request(order.name)
		finally:
			frappe.set_user("Administrator")
		self.assertNotEqual(replacement, request)

	def test_stock_entry_and_outsider_guards(self):
		receive_stock()
		order = self._claimed_order("Issue from Stock")
		frappe.set_user(self.tech)
		try:
			self.assertRaises(frappe.PermissionError, create_stock_entry, order.name)
		finally:
			frappe.set_user("Administrator")

		frappe.set_user(self.storekeeper)
		try:
			entry = create_stock_entry(order.name)
			self.assertRaises(frappe.ValidationError, create_stock_entry, order.name)
		finally:
			frappe.set_user("Administrator")
		self.assertEqual(frappe.db.get_value("Stock Entry", entry, "stock_entry_type"), "Material Issue")

		frappe.set_user(make_user("parts.outsider@example.com"))
		try:
			self.assertRaises(frappe.PermissionError, create_stock_entry, order.name)
			self.assertRaises(frappe.PermissionError, create_material_request, order.name)
		finally:
			frappe.set_user("Administrator")
