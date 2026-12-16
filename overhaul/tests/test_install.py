import frappe

from overhaul.setup.custom_fields import CUSTOM_FIELDS
from overhaul.setup.install import PARTS_PRICE_LIST, _ensure_parts_price_list, after_migrate
from overhaul.setup.portal import WEB_FORM_CLIENT_SCRIPT, WEB_FORM_ROUTE, ensure_portal_web_form
from overhaul.setup.uninstall import before_uninstall
from overhaul.setup.workflow import TRANSITIONS, WORKFLOW_NAME
from overhaul.tests.utils import TEST_DEVICE_TYPE, OverhaulTestCase, make_customer, make_user


class TestInstall(OverhaulTestCase):
	def test_migrate_schema_workflow_and_settings(self):
		from overhaul.overhaul.technician import IN_HOUSE_GROUP, ON_SITE_GROUP

		after_migrate()
		after_migrate()

		workflow = frappe.get_doc("Workflow", WORKFLOW_NAME)
		self.assertEqual(len(workflow.transitions), len(TRANSITIONS))
		state_roles = {}
		for row in workflow.states:
			state_roles.setdefault(row.state, set()).add(row.allow_edit)
		self.assertEqual(state_roles["Draft"], {"Sales User", "Maintenance Manager"})
		for dispatch_state in ("Waiting For Delivery", "Sent for Delivery"):
			self.assertEqual(
				state_roles[dispatch_state], {"Maintenance Manager", "Stock User", "Delivery User"}
			)
		for action in ("Dispatch", "Mark Delivered"):
			allowed = {row.allowed for row in workflow.transitions if row.action == action}
			self.assertEqual(allowed, {"Maintenance Manager", "Stock User", "Delivery User"}, action)

		for doctype, fields in CUSTOM_FIELDS.items():
			meta = frappe.get_meta(doctype)
			for field in fields:
				self.assertTrue(meta.has_field(field["fieldname"]), f"{doctype}.{field['fieldname']}")
		if frappe.db.exists("DocType", "Employee Grade"):  # HRMS
			self.assertFalse(
				frappe.get_meta("Employee Grade").has_field("overhaul_accepted_technician_commission_percent")
			)
		for dt in ("Overhaul Order Item", "Overhaul Release Log", "Overhaul Work Log"):
			self.assertEqual(frappe.get_meta(dt).permissions, [])
		for pf in ("Overhaul Device Sticker", "Overhaul Service Receipt"):
			self.assertEqual(frappe.db.get_value("Print Format", pf, "standard"), "Yes")

		self.assertTrue(frappe.db.exists("Employee Group", IN_HOUSE_GROUP))
		self.assertTrue(frappe.db.exists("Employee Group", ON_SITE_GROUP))
		settings = frappe.get_single("Overhaul Settings")
		self.assertEqual(settings.order_id_prefix, "OH")
		self.assertTrue(settings.enable_commission)

		frappe.db.set_single_value("Selling Settings", "selling_price_list", PARTS_PRICE_LIST)
		_ensure_parts_price_list()
		self.assertNotEqual(
			frappe.db.get_single_value("Selling Settings", "selling_price_list"), PARTS_PRICE_LIST
		)

	def test_devices_use_erpnext_brands(self):
		if not frappe.db.exists("Brand", "_Test Overhaul Brand"):
			frappe.get_doc({"doctype": "Brand", "brand": "_Test Overhaul Brand"}).insert()
		device = frappe.get_doc(
			{
				"doctype": "Overhaul Customer Device",
				"customer": make_customer(),
				"device_type": TEST_DEVICE_TYPE,
				"brand": "_Test Overhaul Brand",
				"serial_number": "SN-BRAND-TEST-001",
			}
		).insert(ignore_permissions=True)
		with self.assertRaises(frappe.LinkExistsError):
			frappe.delete_doc("Brand", "_Test Overhaul Brand")
		device.delete(ignore_permissions=True)

	def test_uninstall_reinstall_and_portal_webform(self):
		sales_user = make_user("uninstall.sales@example.com", roles=["Sales User"])
		before_uninstall()
		for doctype in ("Customer", "Address", "Contact", "Brand"):
			self.assertTrue(frappe.permissions.has_permission(doctype, "read", user=sales_user), doctype)
		after_migrate()
		self.assertTrue(frappe.db.exists("Workflow", WORKFLOW_NAME))
		self.assertTrue(frappe.db.exists("Notification", "Overhaul Order Ready to Bill"))

		ensure_portal_web_form()
		name = frappe.db.get_value("Web Form", {"route": WEB_FORM_ROUTE})
		frappe.db.set_value("Web Form", name, {"introduction_text": "Our own words", "client_script": ""})
		ensure_portal_web_form()
		form = frappe.get_doc("Web Form", name)
		self.assertEqual(form.introduction_text, "Our own words")
		self.assertEqual(form.client_script, WEB_FORM_CLIENT_SCRIPT)
