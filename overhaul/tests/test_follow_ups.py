from unittest.mock import MagicMock, patch

import frappe
from frappe.utils import add_days, nowdate

from overhaul.overhaul import commission
from overhaul.overhaul.access import get_active_company
from overhaul.overhaul.commission import (
	calculate_order_commissions,
	get_commission_rates_for_employee,
	record_payroll_commissions,
	reverse_payroll_commissions,
)
from overhaul.overhaul.device_registration import on_sales_document_submit
from overhaul.overhaul.follow_ups import (
	book_on_site_service,
	process_delivered_order_followups,
	process_device_followups,
)
from overhaul.tests.utils import (
	DESIGNATION_RATES,
	SERVICE_ITEM,
	TEST_DEVICE_CATEGORY,
	TEST_REPAIR_PRICE,
	OverhaulTestCase,
	company,
	ensure_test_catalog,
	make_customer,
	make_employee,
	make_order,
	make_technician,
	make_user,
	transition,
)

DEVICE_GROUP = "_Test Air Conditioners"
DEVICE_ITEM = "_Test Split AC"
NO_WARRANTY_ITEM = "_Test Plain AC"


def billed(amount):
	"""Stand in for the order's repair line on a submitted Sales Invoice."""
	return patch.object(commission, "commission_base", return_value=amount)


class TestCommissionAndFollowUps(OverhaulTestCase):
	def setUp(self):
		self.customer = make_customer()
		ensure_test_catalog()
		if frappe.db.get_value("Item Group", DEVICE_GROUP, "parent_item_group") not in (
			None,
			TEST_DEVICE_CATEGORY,
		):
			frappe.db.delete("Item Group", DEVICE_GROUP)
			frappe.db.delete("Item", {"item_group": DEVICE_GROUP})
		if not frappe.db.exists("Item Group", DEVICE_GROUP):
			frappe.get_doc(
				{
					"doctype": "Item Group",
					"item_group_name": DEVICE_GROUP,
					"parent_item_group": TEST_DEVICE_CATEGORY,
					"overhaul_device": 1,
					"overhaul_service_item": SERVICE_ITEM,
					"overhaul_followup_days": 180,
					"overhaul_followup_action": "Both",
				}
			).insert()
		if not frappe.db.exists("Item", DEVICE_ITEM):
			frappe.get_doc(
				{
					"doctype": "Item",
					"item_code": DEVICE_ITEM,
					"item_group": DEVICE_GROUP,
					"stock_uom": "Nos",
					"is_stock_item": 0,
					"warranty_period": 365,
				}
			).insert()
		if not frappe.db.exists("Item", NO_WARRANTY_ITEM):
			frappe.get_doc(
				{
					"doctype": "Item",
					"item_code": NO_WARRANTY_ITEM,
					"item_group": DEVICE_GROUP,
					"stock_uom": "Nos",
					"is_stock_item": 0,
					"warranty_period": 0,
				}
			).insert()

	def test_commission_rates_designation_and_disabled_user_guards(self):
		frappe.db.set_single_value("Overhaul Settings", "front_desk_charge", 300)
		lead, lead_employee = make_technician(
			"crm.lead@example.com",
			grade="G5 — Lead / Senior Specialist",
			designation="Lead Electronics Technician",
		)
		_, junior_employee = make_technician(
			"crm.junior@example.com",
			grade="G1 — Entry",
			designation="Mechanical Technician I",
		)
		sw_emp = make_employee(
			make_user("crm.sw@example.com"),
			technician=False,
			grade="G2 — Developing",
			designation="Software Engineer II",
		)
		self.assertEqual(get_commission_rates_for_employee(lead_employee), (30.0, 12.0))
		self.assertEqual(get_commission_rates_for_employee(sw_emp), (0.0, 0.0))

		order = transition(make_order(), "Submit to Queue", "Administrator")
		order = transition(order, "Accept Order", lead)
		order.assistant_technician = junior_employee
		with billed(TEST_REPAIR_PRICE):
			order.save()
		self.assertEqual(order.accepted_technician_commission, TEST_REPAIR_PRICE * 30 / 100)
		self.assertEqual(order.assistant_technician_commission, TEST_REPAIR_PRICE * 3 / 100)

		order.assistant_technician = lead_employee
		self.assertRaises(frappe.ValidationError, order.save)
		order.reload()

		no_desig, _ = make_technician("crm.nodesig@example.com", grade="G2 — Developing", designation=None)
		self.assertRaises(
			frappe.ValidationError,
			transition,
			transition(make_order(), "Submit to Queue", "Administrator"),
			"Accept Order",
			no_desig,
		)

		disabled_tech, disabled_emp = make_technician("crm.disableduser@example.com")
		frappe.db.set_value("User", disabled_tech, "enabled", 0)
		o2 = transition(make_order(), "Submit to Queue", "Administrator")
		o2.accepted_technician = disabled_emp
		self.assertRaises(frappe.PermissionError, o2.save)  # only Accept sets the technician
		o2.reload()
		o2.assistant_technician = disabled_emp
		self.assertRaises(frappe.ValidationError, o2.save)

		frappe.db.set_single_value("Overhaul Settings", "enable_commission", 0)
		try:
			order.append(
				"work_logs",
				{
					"employee": lead_employee,
					"started_at": "2026-01-01 09:00:00",
					"ended_at": "2026-01-01 10:00:00",
					"commission_rate": 30,
				},
			)
			order.flags.overhaul_logs_written_by_server = True
			order.save()
			self.assertEqual(
				(order.accepted_technician_commission, order.assistant_technician_commission), (0.0, 0.0)
			)
			self.assertEqual(order.work_logs[-1].commission_amount, 0.0)
		finally:
			frappe.db.set_single_value("Overhaul Settings", "enable_commission", 1)

	def test_payroll_commission_booking_reconciliation_and_reversal(self):
		lead, lead_emp = make_technician(
			"crm.pay.lead@example.com", designation="Senior Electronics Technician"
		)
		_, assist_emp = make_technician("crm.pay.assist@example.com", designation="Mechanical Technician II")
		order = transition(make_order(), "Submit to Queue", "Administrator")
		order = transition(order, "Accept Order", lead)
		order.assistant_technician = assist_emp
		with billed(TEST_REPAIR_PRICE):
			calculate_order_commissions(order)

		real_get_value = frappe.db.get_value
		real_new_doc = frappe.new_doc
		created_docs = []

		def get_value(doctype, *args, **kwargs):
			if doctype == "Additional Salary":
				return None
			if doctype == "Salary Structure Assignment":
				return "SSA-TEST"
			return real_get_value(doctype, *args, **kwargs)

		def fake_new_doc(dt, **kw):
			if dt == "Additional Salary":
				doc = MagicMock()
				created_docs.append(doc)
				return doc
			return real_new_doc(dt, **kw)

		with (
			patch.object(frappe.db, "get_value", side_effect=get_value),
			patch.object(frappe, "new_doc", side_effect=fake_new_doc),
		):
			record_payroll_commissions(order)

		self.assertEqual(len(created_docs), 2)
		by_emp = {d.employee: d for d in created_docs}
		self.assertEqual(by_emp[lead_emp].amount, TEST_REPAIR_PRICE * 25 / 100)
		self.assertEqual(by_emp[assist_emp].amount, TEST_REPAIR_PRICE * 5 / 100)
		for doc in created_docs:
			self.assertEqual(doc.overwrite_salary_structure_amount, 0)
			self.assertEqual(doc.company, get_active_company())
			doc.insert.assert_called_once()
			doc.submit.assert_called_once()

		stale_doc = MagicMock()
		with (
			patch.object(frappe, "get_all", return_value=["AS-STALE"]),
			patch.object(frappe, "get_doc", return_value=stale_doc),
		):
			reverse_payroll_commissions(order.name)
		stale_doc.cancel.assert_called_once()

	def test_sales_device_registration_accounts_user_and_return_guards(self):
		accounts_user = make_user("crm.accounts@example.com", roles=["Accounts User"])
		invoice = frappe.get_doc(
			{
				"doctype": "Sales Invoice",
				"company": company(),
				"customer": self.customer,
				"items": [
					{"item_code": DEVICE_ITEM, "qty": 1, "rate": 45000, "serial_no": "_TEST-AC-001"},
					{"item_code": NO_WARRANTY_ITEM, "qty": 1, "rate": 30000, "serial_no": "_TEST-AC-NOWAR"},
				],
			}
		).insert()

		# Accounts User lacks read on Overhaul Order/Device, yet device registration succeeds.
		frappe.set_user(accounts_user)
		try:
			on_sales_document_submit(invoice)
		finally:
			frappe.set_user("Administrator")

		device = frappe.get_doc("Overhaul Customer Device", {"serial_number": "_TEST-AC-001"})
		self.assertEqual(
			(device.customer, device.sales_invoice, device.has_warranty), (self.customer, invoice.name, 1)
		)
		self.assertEqual(str(device.next_followup_date), str(add_days(invoice.posting_date, 180)))

		# Item without warranty period or Serial No expiry keeps has_warranty = 0.
		no_war = frappe.get_doc("Overhaul Customer Device", {"serial_number": "_TEST-AC-NOWAR"})
		self.assertEqual(no_war.has_warranty, 0)

		# Subsequent sales doc preserves initial purchase/warranty/followup state.
		device.db_set("followup_status", "Followed Up")
		dn = frappe.get_doc(
			{
				"doctype": "Delivery Note",
				"company": company(),
				"customer": self.customer,
				"posting_date": "2026-02-15",
				"items": [{"item_code": DEVICE_ITEM, "qty": 1, "rate": 45000, "serial_no": "_TEST-AC-001"}],
			}
		).insert()
		on_sales_document_submit(dn)
		device.reload()
		self.assertEqual((device.delivery_note, device.followup_status), (dn.name, "Followed Up"))

		# Return / Credit Note documents are skipped.
		credit_note = frappe._dict(
			doctype="Sales Invoice",
			name="RET-001",
			is_return=1,
			customer=self.customer,
			items=[{"item_code": DEVICE_ITEM, "serial_no": "_TEST-AC-RETURN"}],
		)
		on_sales_document_submit(credit_note)
		self.assertFalse(frappe.db.exists("Overhaul Customer Device", {"serial_number": "_TEST-AC-RETURN"}))

	def test_followup_schedulers_and_error_isolation(self):
		dev1 = frappe.get_doc(
			{
				"doctype": "Overhaul Customer Device",
				"customer": self.customer,
				"device": DEVICE_GROUP,
				"item_code": DEVICE_ITEM,
				"serial_number": "_TEST-AC-002",
				"next_followup_date": add_days(nowdate(), -1),
				"followup_status": "Pending",
			}
		).insert()
		dev2 = frappe.get_doc(
			{
				"doctype": "Overhaul Customer Device",
				"customer": self.customer,
				"device": DEVICE_GROUP,
				"item_code": DEVICE_ITEM,
				"serial_number": "_TEST-AC-002B",
				"next_followup_date": add_days(nowdate(), -1),
				"followup_status": "Pending",
			}
		).insert()

		from overhaul.overhaul import follow_ups

		real_exec = follow_ups._execute_followup_for_device

		def flaky_exec(dev_dict):
			if dev_dict["name"] == dev1.name:
				raise RuntimeError("simulated device failure")
			return real_exec(dev_dict)

		with patch.object(follow_ups, "_execute_followup_for_device", side_effect=flaky_exec):
			process_device_followups()

		dev1.reload()
		dev2.reload()
		self.assertEqual(dev1.followup_status, "Pending")
		self.assertEqual(dev2.followup_status, "Followed Up")
		self.assertTrue(
			frappe.db.exists(
				"ToDo", {"reference_type": dev2.doctype, "reference_name": dev2.name, "status": "Open"}
			)
		)

		order = make_order()
		frappe.db.set_value(
			"Overhaul Order",
			order.name,
			{"workflow_state": "Delivered", "delivered_at": add_days(nowdate(), -30)},
		)
		process_delivered_order_followups()
		self.assertEqual(frappe.db.get_value("Overhaul Order", order.name, "followup_completed"), 1)

	def test_book_on_site_service_uses_item_group(self):
		device = frappe.get_doc(
			{
				"doctype": "Overhaul Customer Device",
				"customer": self.customer,
				"device": DEVICE_GROUP,
				"item_code": DEVICE_ITEM,
				"serial_number": "_TEST-AC-003",
				"followup_status": "Followed Up",
			}
		).insert()
		result = book_on_site_service(device.name)
		order = frappe.get_doc("Overhaul Order", result["order_name"])
		self.assertEqual(
			(order.customer_device, order.order_type, order.service_mode), (device.name, "Service", "On-Site")
		)
		self.assertEqual(
			frappe.db.get_value(device.doctype, device.name, "followup_status"), "Service Booked"
		)
