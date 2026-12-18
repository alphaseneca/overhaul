import frappe

from overhaul.overhaul.batch_intake import get_batch_units
from overhaul.overhaul.order_id import generate_order_id
from overhaul.tests.utils import OverhaulTestCase, company, make_customer, make_order

DEVICE = {"device": "_Test Device Type"}


class TestOrderPrintsAndPrefixes(OverhaulTestCase):
	def test_order_id_prefix_drives_monotonic_sequence_and_print_barcodes(self):
		settings = frappe.get_single("Overhaul Settings")
		original_prefix = settings.order_id_prefix
		self.addCleanup(frappe.db.set_single_value, "Overhaul Settings", "order_id_prefix", original_prefix)

		frappe.db.set_single_value("Overhaul Settings", "order_id_prefix", "SRV")
		first = generate_order_id()
		second = generate_order_id()
		self.assertRegex(first, r"^SRV\d{6}\d{4}$")
		self.assertEqual(int(second[-4:]), int(first[-4:]) + 1)

		brand_name = "_Test Print Brand"
		if not frappe.db.exists("Brand", brand_name):
			frappe.get_doc({"doctype": "Brand", "brand": brand_name}).insert(ignore_permissions=True)

		order = make_order(
			brand=brand_name,
			model="Bravia X90",
			serial_no="SN-9901",
			issue_description="No backlight on HDMI 1",
		)
		self.assertRegex(order.order_id, r"^SRV\d{6}\d{4}$")

		sticker_html = frappe.get_print("Overhaul Order", order.name, print_format="Overhaul Device Sticker")
		self.assertIn("60mm 40mm", sticker_html)
		self.assertIn(f'data-barcode-value="{order.order_id}"', sticker_html)
		self.assertIn(order.customer_name, sticker_html)
		self.assertIn("<div>_Test Device Type</div>", sticker_html)
		self.assertIn(f"<div>{brand_name}</div>", sticker_html)
		self.assertIn("Technical Support", sticker_html)

		receipt_html = frappe.get_print("Overhaul Order", order.name, print_format="Overhaul Service Receipt")
		self.assertIn(f'data-barcode-value="{order.order_id}"', receipt_html)
		self.assertIn(company(), receipt_html)
		self.assertIn(brand_name, receipt_html)
		self.assertIn("SN-9901", receipt_html)
		self.assertIn("No backlight on HDMI 1", receipt_html)

	def test_batch_unit_stickers_and_receipts_print_distinct_unit_barcodes(self):
		order = make_order(
			customer=make_customer(),
			is_batch=1,
			batch_units=[DEVICE, DEVICE, DEVICE],
		)
		units = get_batch_units(order.batch_order_id)
		self.assertEqual(len(units), 3)

		barcodes = set()
		for unit in units:
			sticker_html = frappe.get_print(
				"Overhaul Order", unit.name, print_format="Overhaul Device Sticker"
			)
			self.assertIn(f'data-barcode-value="{unit.order_id}"', sticker_html)
			self.assertIn("60mm 40mm", sticker_html)
			barcodes.add(unit.order_id)
		self.assertEqual(len(barcodes), 3)

	def test_order_prints_escape_html_and_xss_payloads(self):
		order = make_order(
			device_description='<script>alert("dev")</script>',
			issue_description='<img src=x onerror="alert(1)">Broken port',
			serial_no="<b>SN</b>",
		)
		for fmt in ("Overhaul Device Sticker", "Overhaul Service Receipt"):
			html = frappe.get_print("Overhaul Order", order.name, print_format=fmt)
			self.assertNotIn('<script>alert("dev")</script>', html, fmt)
			self.assertNotIn('<img src=x onerror="alert(1)">', html, fmt)
			self.assertNotIn("<b>SN</b>", html, fmt)

	def test_overhaul_service_receipt_raw_escpos_and_html_width(self):
		from frappe.www.printview import get_rendered_raw_commands

		brand_name = "_Test Print Brand"
		if not frappe.db.exists("Brand", brand_name):
			frappe.get_doc({"doctype": "Brand", "brand": brand_name}).insert(ignore_permissions=True)

		order = make_order(
			brand=brand_name,
			model="XPS 15",
			serial_no="SN-RAW-1",
			issue_description='<div class="ql-editor read-mode"><p>Fan noise \x1b[31m loud</p></div>',
		)
		html = frappe.get_print("Overhaul Order", order.name, print_format="Overhaul Service Receipt")
		self.assertIn("80mm", html)
		self.assertIn("width: 80mm; max-width: 80mm;", html)
		self.assertIn("Fan noise", html)
		self.assertNotIn("ql-editor", html)

		if "printer_integration" not in frappe.get_installed_apps():
			self.assertFalse(frappe.db.exists("Print Format", "Overhaul Service Receipt ESC POS"))
			return

		raw_pf = frappe.get_doc("Print Format", "Overhaul Service Receipt ESC POS")
		self.assertEqual(raw_pf.raw_printing, 1)
		self.assertEqual(raw_pf.doc_type, "Overhaul Order")

		raw = get_rendered_raw_commands(
			doc="Overhaul Order",
			name=order.name,
			print_format="Overhaul Service Receipt ESC POS",
		)["raw_commands"]
		self.assertTrue(raw.startswith("\x1b@"))
		self.assertIn(f"\x1dkI{chr(len(order.order_id) + 2)}{{B{order.order_id}", raw)
		self.assertIn("Service Receipt", raw)
		self.assertIn("SN-RAW-1", raw)
		self.assertIn("Fan noise [31m loud", raw)
		self.assertNotIn("\x1b[31m", raw)
		self.assertTrue(raw.endswith("\x1dV\x42\x00"))

		sticker_raw_pf = frappe.get_doc("Print Format", "Overhaul Device Sticker TSPL")
		self.assertEqual(sticker_raw_pf.raw_printing, 1)
		self.assertEqual(sticker_raw_pf.doc_type, "Overhaul Order")
		sticker_tspl = get_rendered_raw_commands(
			doc="Overhaul Order",
			name=order.name,
			print_format="Overhaul Device Sticker TSPL",
		)["raw_commands"]
		self.assertIn("SIZE 60 mm,40 mm\r\nGAP 3 mm,0 mm\r\n", sticker_tspl)
		self.assertRegex(sticker_tspl, rf'BARCODE \d+,228,"128",48,0,0,3,6,"{order.order_id}"')
		self.assertRegex(sticker_tspl, rf'TEXT \d+,284,"2",0,1,1,"{order.order_id}"')
		self.assertIn('M2,"BEGIN:VCARD\r\nVERSION:3.0\r\n', sticker_tspl)
		self.assertIn('"Technical"', sticker_tspl)
		self.assertIn("PRINT 1\r\n", sticker_tspl)
