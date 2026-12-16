import frappe
from frappe.utils import now_datetime

from overhaul.overhaul.assignment import release_order
from overhaul.overhaul.doctype.overhaul_order.overhaul_order import get_order_by_id
from overhaul.overhaul.order_id import generate_order_id
from overhaul.overhaul.pricing import get_device_billing_context
from overhaul.overhaul.work_log import end_work_log, start_work_log
from overhaul.tests.utils import (
	DESIGNATION_RATES,
	SERVICE_ITEM,
	TEST_DEVICE_TYPE,
	TEST_SERVICE_CHARGE,
	OverhaulTestCase,
	complete_repair,
	log_work,
	make_address,
	make_customer,
	make_order,
	make_technician,
	make_user,
	transition,
)


class TestOverhaulOrder(OverhaulTestCase):
	def setUp(self):
		self.tech, self.tech_employee = make_technician("wf.tech@example.com")

	def test_intake_ids_addresses_lookup_and_identity_lock(self):
		first, second = generate_order_id(), generate_order_id()
		self.assertEqual(int(second[-4:]), int(first[-4:]) + 1)

		order = make_order()
		self.assertTrue(order.name.startswith("OH-"))
		self.assertRegex(order.order_id, r"^OH\d{6}\d{4}$")
		self.assertEqual(order.batch_order_id, order.order_id)
		self.assertEqual((order.unit_number, order.total_units), ("0x1", 1))
		self.assertEqual((order.service_charge, order.workflow_state), (TEST_SERVICE_CHARGE, "Draft"))
		self.assertTrue(order.customer_address)

		# Post-insert identity fields cannot be modified.
		order.batch_order_id = "<script>alert(1)</script>"
		self.assertRaises(frappe.PermissionError, order.save)
		order.reload()

		# get_order_by_id hides accepted_technician from non-permlevel-2 roles.
		order = transition(order, "Submit to Queue", "Administrator")
		order = transition(order, "Accept Order", self.tech)
		self.assertEqual(get_order_by_id(order.order_id).accepted_technician, self.tech_employee)
		dispatch = make_user("ord.dispatch@example.com", roles=["Delivery User"])
		frappe.set_user(dispatch)
		try:
			public_info = get_order_by_id(order.order_id)
			self.assertNotIn("accepted_technician", public_info)
		finally:
			frappe.set_user("Administrator")
		self.assertRaises(frappe.DoesNotExistError, get_order_by_id, "NO-SUCH-CODE")

		# Address and fulfillment rules.
		stranger = make_customer("_Test Other Customer")
		foreign = make_address(stranger, title="_Test Foreign Address")
		self.assertRaises(
			frappe.ValidationError, make_order, customer=make_customer(), customer_address=foreign
		)
		no_addr_cust = make_customer(name="_Test Cust No Address", with_address=False)
		self.assertRaises(
			frappe.ValidationError,
			make_order,
			customer=no_addr_cust,
			pickup_from_customer=1,
			customer_address=None,
		)
		onsite = make_order(service_mode="On-Site", pickup_from_customer=1)
		self.assertEqual((onsite.pickup_from_customer, onsite.delivery_to_customer), (0, 0))

	def test_device_sync_runs_before_validation_and_billing(self):
		other_group = "_Test Other Device Group"
		if not frappe.db.exists("Item Group", other_group):
			frappe.get_doc(
				{
					"doctype": "Item Group",
					"item_group_name": other_group,
					"parent_item_group": "All Item Groups",
					"is_overhaul_device": 1,
					"overhaul_repair_item": SERVICE_ITEM,
				}
			).insert()
		device = frappe.get_doc(
			{
				"doctype": "Overhaul Customer Device",
				"customer": make_customer(),
				"device_type": TEST_DEVICE_TYPE,
				"serial_number": "SYNC-DEV-01",
			}
		).insert()

		# Stale device_type on order is overwritten from customer_device before validation.
		order = make_order(
			customer=device.customer, customer_device=device.name, device_type=other_group, service_charge=0
		)
		self.assertEqual(order.device_type, TEST_DEVICE_TYPE)
		self.assertEqual(order.service_charge, TEST_SERVICE_CHARGE)

		frappe.db.set_value("Item Group", TEST_DEVICE_TYPE, "overhaul_service_item", SERVICE_ITEM)
		svc_order = make_order(order_type="Service")
		self.assertEqual(get_device_billing_context(svc_order)["billing_item"], SERVICE_ITEM)

	def test_workflow_accept_complete_and_mode_guards(self):
		order = transition(make_order(), "Submit to Queue", "Administrator")
		order = transition(order, "Accept Order", self.tech)
		self.assertEqual((order.workflow_state, order.accepted_technician), ("In Repair", self.tech_employee))
		self.assertTrue(order.accepted_at)
		self.assertEqual(
			order.accepted_technician_name,
			frappe.db.get_value("Employee", self.tech_employee, "employee_name"),
		)

		svc = transition(make_order(order_type="Service"), "Submit to Queue", "Administrator")
		self.assertEqual(transition(svc, "Accept Order", self.tech).workflow_state, "In Servicing")

		onsite_tech, _ = make_technician("wf.onsite@example.com", service_mode="On-Site")
		self.assertRaises(
			frappe.PermissionError,
			transition,
			transition(make_order(), "Submit to Queue", "Administrator"),
			"Accept Order",
			onsite_tech,
		)

		front_desk = make_user("wf.frontdesk@example.com", roles=["Sales User"])
		self.assertRaises(
			frappe.ValidationError,
			transition,
			transition(make_order(), "Submit to Queue", front_desk),
			"Accept Order",
			front_desk,
		)

		self.assertRaises(frappe.ValidationError, transition, order, "Repair/Service Completed", self.tech)
		self.assertEqual(complete_repair(make_order(), self.tech).workflow_state, "Ready to Bill")

	def test_release_closes_all_open_work_logs(self):
		assistant, assistant_emp = make_technician("wf.rel.assist@example.com")
		order = transition(make_order(), "Submit to Queue", "Administrator")
		order = transition(order, "Accept Order", self.tech)
		order.assistant_technician = assistant_emp
		order.save()

		for user in (self.tech, assistant):
			frappe.set_user(user)
			try:
				start_work_log(order.name)
			finally:
				frappe.set_user("Administrator")

		self.assertRaises(frappe.ValidationError, transition, order, "Release", self.tech)
		frappe.set_user(self.tech)
		try:
			self.assertRaises(frappe.ValidationError, release_order, order.name, "")
			self.assertRaises(frappe.ValidationError, release_order, order.name, "Other")
			release_order(order.name, "Parts Not Available")
		finally:
			frappe.set_user("Administrator")

		order.reload()
		self.assertEqual(order.workflow_state, "Open")
		self.assertIsNone(order.accepted_technician)
		self.assertTrue(all(row.ended_at for row in order.work_logs))
		self.assertEqual(order.release_logs[-1].release_reason, "Parts Not Available")

	def test_work_log_sessions_and_tamper_guards(self):
		primary, primary_emp = make_technician(
			"wl.primary@example.com",
			grade="G5 — Lead / Senior Specialist",
			designation="Lead Electronics Technician",
		)
		assistant, assistant_emp = make_technician(
			"wl.assistant@example.com",
			grade="G1 — Entry",
			designation="Mechanical Technician I",
		)
		other, _ = make_technician("wl.other@example.com")

		order = transition(make_order(), "Submit to Queue", "Administrator")
		order = transition(order, "Accept Order", primary)
		order.assistant_technician = assistant_emp
		order.save()

		frappe.set_user(other)
		try:
			self.assertRaises(frappe.PermissionError, start_work_log, order.name)
		finally:
			frappe.set_user("Administrator")

		frappe.set_user(primary)
		try:
			start_work_log(order.name)
		finally:
			frappe.set_user("Administrator")

		frappe.set_user(assistant)
		try:
			start_work_log(order.name)
			status = end_work_log(order.name, work_description="Assisted diagnostics")
			self.assertFalse(status["can_mark_repaired"])
		finally:
			frappe.set_user("Administrator")

		frappe.set_user(primary)
		try:
			end_status = end_work_log(order.name, work_description="Completed repair")
			self.assertTrue(end_status["can_mark_repaired"])
		finally:
			frappe.set_user("Administrator")

		order.reload()
		by_emp = {row.employee: row for row in order.work_logs}
		self.assertEqual(
			by_emp[assistant_emp].commission_rate, DESIGNATION_RATES["Mechanical Technician I"][1]
		)
		self.assertEqual(
			by_emp[primary_emp].commission_rate, DESIGNATION_RATES["Lead Electronics Technician"][0]
		)

		# Technicians cannot forge the logged duration.
		frappe.set_user(primary)
		try:
			doc = frappe.get_doc("Overhaul Order", order.name)
			doc.work_logs[0].duration_minutes = 9999
			self.assertRaises(frappe.PermissionError, doc.save)
		finally:
			frappe.set_user("Administrator")
