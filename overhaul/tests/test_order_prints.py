from unittest import skipUnless

import frappe
from frappe.www.printview import get_rendered_raw_commands

from overhaul.overhaul.batch_intake import get_batch_units
from overhaul.overhaul.order_id import generate_order_id
from overhaul.tests.utils import TEST_DEVICE_TYPE, OverhaulTestCase, company, make_customer, make_order

RECEIPT = "Overhaul Service Receipt ESC POS"
STICKER = "Overhaul Device Sticker TSPL"
BRAND = "_Test Print Brand"


def printer_integration_installed() -> bool:
	return "printer_integration" in frappe.get_installed_apps()


def render(order_name: str, print_format: str) -> str:
	rendered = get_rendered_raw_commands(doc="Overhaul Order", name=order_name, print_format=print_format)
	return rendered["raw_commands"]


class TestOrderPrintsAndPrefixes(OverhaulTestCase):
	def setUp(self):
		super().setUp()
		if not frappe.db.exists("Brand", BRAND):
			frappe.get_doc({"doctype": "Brand", "brand": BRAND}).insert(ignore_permissions=True)

	def test_order_id_prefix_drives_monotonic_sequence(self):
		prefix = frappe.db.get_single_value("Overhaul Settings", "order_id_prefix")
		self.addCleanup(frappe.db.set_single_value, "Overhaul Settings", "order_id_prefix", prefix)
		frappe.db.set_single_value("Overhaul Settings", "order_id_prefix", "SRV")
		first = generate_order_id()
		second = generate_order_id()
		self.assertRegex(first, r"^SRV\d{6}\d{4}$")
		self.assertEqual(int(second[-4:]), int(first[-4:]) + 1)
		self.assertRegex(make_order().order_id, r"^SRV\d{6}\d{4}$")

	def test_formats_are_editable_records_only_with_printer_integration(self):
		for name in (RECEIPT, STICKER):
			if not printer_integration_installed():
				self.assertFalse(frappe.db.exists("Print Format", name))
				continue
			print_format = frappe.get_doc("Print Format", name)
			self.assertEqual(
				(print_format.standard, print_format.raw_printing, print_format.module),
				("No", 1, "Overhaul"),
			)
			self.assertIn("{{", print_format.raw_commands)

	@skipUnless(printer_integration_installed(), "Printer Integration is not installed")
	def test_service_receipt_esc_pos(self):
		order = make_order(
			brand=BRAND,
			model="XPS 15",
			serial_no="SN-RAW-1",
			issue_description='<div class="ql-editor read-mode"><p>Fan noise \x1b[31m loud</p></div>',
		)
		raw = render(order.name, RECEIPT)
		self.assertTrue(raw.startswith("\x1b@\n"))
		self.assertIn(company(), raw)
		self.assertIn(f"\x1dkI{chr(len(order.order_id) + 2)}{{B{order.order_id}", raw)
		self.assertIn("Service Receipt", raw)
		self.assertIn(BRAND, raw)
		self.assertIn("SN-RAW-1", raw)
		self.assertIn("Fan noise [31m loud", raw)
		self.assertNotIn("\x1b[31m", raw)
		self.assertNotIn("ql-editor", raw)
		self.assertTrue(raw.endswith("\n\n\n\x1dV\x42\x00"))

	@skipUnless(printer_integration_installed(), "Printer Integration is not installed")
	def test_device_sticker_tspl(self):
		order = make_order(brand=BRAND)
		tspl = render(order.name, STICKER)
		self.assertTrue(tspl.startswith("SIZE 60 mm,40 mm\nGAP 3 mm,0 mm\n"))
		# The customer's name wraps onto two lines of the left lane.
		self.assertRegex(
			tspl, r'TEXT 16,\d+,"\d",0,1,1,"_Test Overhaul"\nTEXT 16,\d+,"\d",0,1,1,"Customer"\n'
		)
		self.assertIn(f'"{TEST_DEVICE_TYPE}"', tspl)
		self.assertIn(f'"{BRAND}"', tspl)
		self.assertRegex(tspl, rf'BARCODE \d+,228,"128",48,0,0,3,6,"{order.order_id}"')
		self.assertRegex(tspl, rf'TEXT \d+,284,"2",0,1,1,"{order.order_id}"')
		self.assertIn('M2,"BEGIN:VCARD\r\nVERSION:3.0\r\n', tspl)
		self.assertIn('"Technical"', tspl)
		self.assertTrue(tspl.endswith("PRINT 1"))

	@skipUnless(printer_integration_installed(), "Printer Integration is not installed")
	def test_batch_unit_stickers_print_distinct_unit_barcodes(self):
		device = {"device": TEST_DEVICE_TYPE}
		order = make_order(customer=make_customer(), is_batch=1, batch_units=[device, device, device])
		units = get_batch_units(order.batch_order_id)
		self.assertEqual(len(units), 3)
		for unit in units:
			self.assertIn(f',"{unit.order_id}"\n', render(unit.name, STICKER))
