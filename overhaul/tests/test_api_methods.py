import frappe

from overhaul.overhaul import (
	assignment,
	batch_intake,
	delivery,
	follow_ups,
	invoicing,
	parts,
	work_log,
)
from overhaul.tests.utils import OverhaulTestCase

# Methods that change data accept POST only, so they cannot be triggered by a link (CSRF).
WRITE_METHODS = (
	assignment.release_order,
	batch_intake.add_device_to_batch,
	delivery.create_delivery_note,
	delivery.create_batch_delivery_note,
	invoicing.create_sales_invoice,
	invoicing.create_batch_sales_invoice,
	parts.create_material_request,
	parts.create_stock_entry,
	follow_ups.book_on_site_service,
	work_log.start_work_log,
	work_log.end_work_log,
)


class TestApiMethods(OverhaulTestCase):
	def test_write_methods_are_post_only(self):
		for method in WRITE_METHODS:
			self.assertEqual(
				list(frappe.allowed_http_methods_for_whitelisted_func[method]), ["POST"], method.__name__
			)
