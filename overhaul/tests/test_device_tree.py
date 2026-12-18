"""Device tree: category > sub-category > device, and the pickers built on it."""

import frappe

from overhaul.overhaul.queries import (
	_get_device_category_ancestry,
	device_category_query,
	device_query,
)
from overhaul.tests.utils import (
	TEST_DEVICE_CATEGORY,
	OverhaulTestCase,
	ensure_test_catalog,
	make_customer,
)

CATEGORY = "_Test Tree Category"
SUB = "_Test Tree Sub"
DEVICE = "_Test Tree Device"
OTHER_CATEGORY = "_Test Tree Other"
PARTS = "_Test Tree Parts"
PART_GROUP = "_Test Tree Part Group"


class TestDeviceTree(OverhaulTestCase):
	@classmethod
	def setUpClass(cls):
		frappe.set_user("Administrator")

		def node(name, parent=None, group=0, device=1):
			if not frappe.db.exists("Item Group", name):
				frappe.get_doc(
					{
						"doctype": "Item Group",
						"item_group_name": name,
						"parent_item_group": parent or "All Item Groups",
						"is_group": group,
						"overhaul_device": device,
					}
				).insert(ignore_permissions=True)

		node(CATEGORY, None, 1)
		node(SUB, CATEGORY, 1)
		node(DEVICE, SUB, 0)
		node(OTHER_CATEGORY, None, 1)
		node(PARTS, None, 1, device=0)
		node(PART_GROUP, PARTS, 0, device=0)
		frappe.db.commit()

	def tearDown(self):
		frappe.db.rollback()

	def _order(self, category, device):
		ensure_test_catalog()
		return frappe.get_doc(
			{
				"doctype": "Overhaul Order",
				"customer": make_customer(),
				"device_category": category,
				"device": device,
				"order_type": "Repair",
				"service_mode": "In-House",
				"delivery_to_customer": 1,
				"issue_description": "device tree test",
				"intake_date": frappe.utils.nowdate(),
			}
		)

	def test_device_tree_hierarchy_and_validation(self):
		meta = frappe.get_meta("Item Group")
		self.assertTrue(meta.is_tree)
		self.assertTrue(meta.get_field("lft") and meta.get_field("rgt"))

		child = frappe.get_doc(
			{"doctype": "Item Group", "item_group_name": "_Test Tree New", "parent_item_group": SUB}
		).insert(ignore_permissions=True)
		self.assertTrue(child.overhaul_device)

		self.assertRaises(
			frappe.ValidationError, self._order(None, PART_GROUP).insert, ignore_permissions=True
		)
		self.assertRaises(
			frappe.ValidationError, self._order(OTHER_CATEGORY, DEVICE).insert, ignore_permissions=True
		)
		self.assertRaises(frappe.ValidationError, self._order(CATEGORY, SUB).insert, ignore_permissions=True)

		auto = self._order(None, DEVICE).insert(ignore_permissions=True)
		self.assertEqual(auto.device_category, CATEGORY)

		# Cycle guard in _get_device_category_ancestry stops cleanly on circular parent_item_group.
		with self._patched_cycle():
			res = _get_device_category_ancestry(DEVICE)
			self.assertIsInstance(res, dict)

	def _patched_cycle(self):
		from unittest.mock import patch

		real_get_value = frappe.db.get_value

		def cyclic_get_value(doctype, name, fieldname, *args, **kwargs):
			if doctype == "Item Group" and fieldname == "parent_item_group":
				return SUB if name == DEVICE else DEVICE
			if doctype == "Item Group" and fieldname == "overhaul_device":
				return 1
			return real_get_value(doctype, name, fieldname, *args, **kwargs)

		return patch.object(frappe.db, "get_value", side_effect=cyclic_get_value)

	def test_device_and_category_queries(self):
		all_devices = {d[0] for d in device_query("Item Group", "", "name", 0, 500, {})}
		all_cats = {c[0] for c in device_category_query("Item Group", "", "name", 0, 500, {})}
		self.assertIn(DEVICE, all_devices)
		self.assertNotIn(PART_GROUP, all_devices)
		self.assertIn(CATEGORY, all_cats)
		self.assertNotIn(PARTS, all_cats)
		self.assertNotIn(DEVICE, all_cats)

		self.assertIn(
			DEVICE,
			{d[0] for d in device_query("Item Group", "", "name", 0, 50, {"device_category": CATEGORY})},
		)
		self.assertIn(
			DEVICE, {d[0] for d in device_query("Item Group", "", "name", 0, 50, {"device_category": SUB})}
		)
		self.assertNotIn(
			DEVICE,
			{
				d[0]
				for d in device_query("Item Group", "", "name", 0, 50, {"device_category": OTHER_CATEGORY})
			},
		)

		top = {c[0] for c in device_category_query("Item Group", "", "name", 0, 50, {})}
		self.assertIn(CATEGORY, top)
		self.assertNotIn(SUB, top)


class TestDeviceItems(OverhaulTestCase):
	def test_a_new_device_gets_its_repairing_and_servicing_items(self):
		ensure_test_catalog()
		name = "_Test Oven Items"
		frappe.db.delete("Item", {"item_group": name})
		frappe.db.delete("Item Group", name)
		group = frappe.get_doc(
			{"doctype": "Item Group", "item_group_name": name, "parent_item_group": TEST_DEVICE_CATEGORY}
		).insert()
		self.assertEqual(group.overhaul_device, 1)
		for field, suffix in (("overhaul_repair_item", "Repairing"), ("overhaul_service_item", "Servicing")):
			item = frappe.db.get_value("Item Group", name, field)
			self.assertEqual(
				frappe.db.get_value("Item", item, ["item_name", "item_group", "is_stock_item"]),
				(f"{name} - {suffix}", name, 0),
			)
		# Saving again links the same Items; a chosen Item is never replaced.
		before = frappe.db.get_value("Item Group", name, ["overhaul_repair_item", "overhaul_service_item"])
		frappe.get_doc("Item Group", name).save()
		self.assertEqual(
			frappe.db.get_value("Item Group", name, ["overhaul_repair_item", "overhaul_service_item"]), before
		)
		self.assertEqual(frappe.db.count("Item", {"item_group": name}), 2)
		# A category gets no Items.
		self.assertFalse(frappe.db.get_value("Item Group", TEST_DEVICE_CATEGORY, "overhaul_repair_item"))
