import frappe

from overhaul.overhaul.batch_intake import add_device_to_batch, get_batch_units
from overhaul.overhaul.commission import get_commission_rates_for_employee
from overhaul.overhaul.delivery import create_batch_delivery_note, create_delivery_note
from overhaul.overhaul.invoicing import create_batch_sales_invoice, create_sales_invoice
from overhaul.overhaul.outcome import mark_not_fixed
from overhaul.overhaul.work_log import start_work_log
from overhaul.tests.utils import (
	PART_ITEM,
	PART_RATE,
	SERVICE_ITEM,
	TEST_DEVICE_TYPE,
	TEST_REPAIR_PRICE,
	OverhaulTestCase,
	company,
	complete_repair,
	make_customer,
	make_order,
	make_technician,
	make_user,
	transition,
)

DEVICE = {"device": TEST_DEVICE_TYPE}


def make_batch(devices, customer=None):
	order = make_order(customer=customer or make_customer(), is_batch=1, batch_units=devices)
	return order.batch_order_id, order


class TestBatchAndBilling(OverhaulTestCase):
	def setUp(self):
		self.tech, _ = make_technician("billing.tech@example.com")
		self.manager = make_user(
			"billing.manager@example.com",
			roles=["Maintenance Manager", "Sales User", "Stock Manager", "Accounts User"],
		)
		self.rider = make_user("billing.rider@example.com", roles=["Delivery User", "Stock User"])

	def _ready_for_delivery(self, order):
		order = complete_repair(order, self.tech)
		inv = frappe.get_doc("Sales Invoice", create_sales_invoice(order.name))
		inv.submit()
		order.reload()
		return order

	def _make_trip(self, notes):
		driver = frappe.get_doc(
			{"doctype": "Driver", "full_name": f"_Test Rider {frappe.generate_hash(length=5)}"}
		).insert()
		vehicle = frappe.get_doc(
			{
				"doctype": "Vehicle",
				"license_plate": f"_TST-{frappe.generate_hash(length=6)}",
				"make": "Yamaha",
				"model": "FZ",
				"last_odometer": 1,
				"fuel_type": "Petrol",
				"uom": "Litre",
			}
		).insert()
		return frappe.get_doc(
			{
				"doctype": "Delivery Trip",
				"company": company(),
				"driver": driver.name,
				"vehicle": vehicle.name,
				"departure_time": frappe.utils.now_datetime(),
				"delivery_stops": [
					{
						"customer": note.customer,
						"address": note.shipping_address_name,
						"delivery_note": note.name,
					}
					for note in notes
				],
			}
		).insert()

	def test_batch_intake_limits_and_monotonic_add_after_delete(self):
		batch, first = make_batch(
			[{**DEVICE, "serial_no": f"SN-{i}"} for i in (1, 2, 3)], customer=make_customer()
		)
		units = get_batch_units(batch)
		self.assertEqual([u.unit_number for u in units], ["0x1", "0x2", "0x3"])
		self.assertEqual([u.order_id for u in units], [f"{batch}-0x{i}" for i in (1, 2, 3)])
		first.reload()
		self.assertFalse(first.is_batch or first.batch_units)

		self.assertRaises(frappe.ValidationError, make_batch, [DEVICE])
		self.assertRaises(frappe.ValidationError, make_batch, [DEVICE] * 16)
		for bad in ("{bad json", "[]", 123, {}):
			self.assertRaises(
				(frappe.ValidationError, frappe.FrappeTypeError), add_device_to_batch, batch, bad
			)

		# Deleting a middle unit and marking one Closed does not collide or mutate Closed.
		frappe.delete_doc("Overhaul Order", units[1].name, force=True, ignore_permissions=True)
		frappe.db.set_value("Overhaul Order", units[0].name, "workflow_state", "Closed")
		added = add_device_to_batch(batch, DEVICE)
		self.assertEqual(added["unit_number"], "0x4")
		self.assertEqual(frappe.db.get_value("Overhaul Order", units[0].name, "total_units"), 3)

	def test_sales_invoice_totals_permissions_and_batch(self):
		frappe.db.set_single_value("Overhaul Settings", "front_desk_charge", 200)
		order = make_order()
		order.append("items", {"stock_action": "Request Material", "item_code": PART_ITEM, "qty": 2})
		order.save()
		self.assertEqual(
			(order.front_desk_charge, order.parts_total, order.total_amount),
			(200, 2 * PART_RATE, 200 + TEST_REPAIR_PRICE + 2 * PART_RATE),
		)

		self.assertRaises(frappe.ValidationError, create_sales_invoice, make_order().name)
		order = complete_repair(order, self.tech)

		frappe.set_user(self.tech)
		try:
			self.assertRaises(frappe.PermissionError, create_sales_invoice, order.name)
		finally:
			frappe.set_user("Administrator")

		invoice = frappe.get_doc("Sales Invoice", create_sales_invoice(order.name))
		self.assertEqual([row.rate for row in invoice.items], [200, TEST_REPAIR_PRICE, PART_RATE])
		self.assertEqual(invoice.total, order.total_amount)
		self.assertEqual(invoice.items[1].item_code, SERVICE_ITEM)

		batch, first_b = make_batch([DEVICE, DEVICE])
		for unit in get_batch_units(batch):
			complete_repair(frappe.get_doc("Overhaul Order", unit.name), self.tech)
		batch_inv = frappe.get_doc("Sales Invoice", create_batch_sales_invoice(batch))
		self.assertEqual(len(batch_inv.items), 4 if first_b.front_desk_charge else 2)
		self.assertEqual({u.sales_invoice for u in get_batch_units(batch)}, {batch_inv.name})

	def test_billing_gate_requires_submitted_matching_invoice_and_role(self):
		order = complete_repair(make_order(), self.tech)
		self.assertRaises(frappe.ValidationError, transition, order, "Send for Delivery", self.manager)
		self.assertRaises(frappe.ValidationError, transition, order, "Close", self.manager)
		self.assertRaises(frappe.ValidationError, create_delivery_note, order.name)

		# Draft invoice is rejected by the billing gate.
		draft_inv = frappe.get_doc("Sales Invoice", create_sales_invoice(order.name))
		order.reload()
		self.assertRaises(frappe.ValidationError, transition, order, "Send for Delivery", self.manager)
		self.assertRaises(frappe.ValidationError, create_delivery_note, order.name)

		# Wrong-customer submitted invoice is rejected too.
		other_cust = make_customer("_Test Wrong Inv Customer")
		foreign_inv = frappe.get_doc(
			{
				"doctype": "Sales Invoice",
				"company": company(),
				"customer": other_cust,
				"items": [{"item_code": SERVICE_ITEM, "qty": 1, "rate": 100}],
			}
		).insert()
		foreign_inv.submit()
		order.sales_invoice = foreign_inv.name
		self.assertRaises(frappe.ValidationError, order.save)

		# The customer's invoice for another order does not bill this one.
		other_order = complete_repair(make_order(customer=order.customer), self.tech)
		other_inv = frappe.get_doc("Sales Invoice", create_sales_invoice(other_order.name))
		other_inv.submit()
		order.reload()
		order.sales_invoice = other_inv.name
		self.assertRaises(frappe.ValidationError, order.save)
		order.reload()

		# Non-billing role cannot manually link sales_invoice.
		draft_inv.submit()
		frappe.set_user(self.rider)
		try:
			doc = frappe.get_doc("Overhaul Order", order.name)
			doc.sales_invoice = foreign_inv.name
			self.assertRaises(frappe.PermissionError, doc.save)
		finally:
			frappe.set_user("Administrator")

	def test_collected_order_skips_delivery_and_copy_starts_clean(self):
		order = complete_repair(make_order(delivery_to_customer=0), self.tech)
		frappe.get_doc("Sales Invoice", create_sales_invoice(order.name)).submit()
		order.reload()
		self.assertEqual(order.workflow_state, "Ready to Bill")
		self.assertRaises(frappe.ValidationError, transition, order, "Send for Delivery", self.manager)

		copy = frappe.copy_doc(order, ignore_no_copy=False)  # as Menu > Duplicate in the desk
		for field in ("sales_invoice", "accepted_technician", "work_logs", "status"):
			self.assertFalse(copy.get(field), field)
		self.assertEqual(transition(order, "Close", self.manager).workflow_state, "Closed")

	def test_sales_invoice_submit_cancel_and_closed_immutability(self):
		order = complete_repair(make_order(delivery_to_customer=1), self.tech)
		inv = frappe.get_doc("Sales Invoice", create_sales_invoice(order.name))
		inv.submit()
		order.reload()
		self.assertEqual(order.workflow_state, "Waiting For Delivery")

		inv.cancel()
		order.reload()
		self.assertEqual((order.workflow_state, order.sales_invoice), ("Ready to Bill", None))

		# Counter/On-Site orders stay Ready to Bill on invoice submit and can close directly.
		onsite = complete_repair(make_order(service_mode="On-Site", delivery_to_customer=0), self.tech)
		onsite_inv = frappe.get_doc("Sales Invoice", create_sales_invoice(onsite.name))
		onsite_inv.submit()
		onsite.reload()
		self.assertEqual(onsite.workflow_state, "Ready to Bill")
		onsite = transition(onsite, "Close", self.manager)
		self.assertEqual((onsite.workflow_state, onsite.docstatus), ("Closed", 0))
		onsite.issue_description = "Changed after closing"
		self.assertRaises(frappe.ValidationError, onsite.save)

		# Cancelling Sales Invoice on a Closed order does not clear sales_invoice.
		onsite_inv.reload()
		onsite_inv.cancel()
		onsite.reload()
		self.assertEqual((onsite.workflow_state, onsite.sales_invoice), ("Closed", onsite_inv.name))

	def test_delivery_note_trip_shipment_and_cancel_rewinds(self):
		from erpnext.stock.doctype.delivery_note.delivery_note import make_shipment

		onsite = complete_repair(make_order(service_mode="On-Site"), self.tech)
		self.assertRaises(frappe.ValidationError, create_delivery_note, onsite.name)

		# Delivery Note + Delivery Trip lifecycle
		order = self._ready_for_delivery(make_order())
		note = frappe.get_doc("Delivery Note", create_delivery_note(order.name))
		frappe.set_user(self.rider)
		try:
			note.submit()
		finally:
			frappe.set_user("Administrator")
		order.reload()
		self.assertEqual((order.delivery_note, order.workflow_state), (note.name, "Waiting For Delivery"))

		trip = self._make_trip([note])
		frappe.set_user(self.rider)
		try:
			trip.submit()
			order.reload()
			self.assertEqual((order.delivery_trip, order.workflow_state), (trip.name, "Sent for Delivery"))
			trip.reload()
			trip.delivery_stops[0].visited = 1
			trip.save()
		finally:
			frappe.set_user("Administrator")

		order.reload()
		self.assertEqual(order.workflow_state, "Delivered")
		self.assertTrue(order.delivered_at and order.followup_date)

		trip.cancel()
		order.reload()
		self.assertEqual(
			(order.workflow_state, order.delivery_trip, order.delivered_at),
			("Waiting For Delivery", None, None),
		)

		# Shipment + logistics_integration comment sync + cancel
		order2 = self._ready_for_delivery(make_order())
		note2 = frappe.get_doc("Delivery Note", create_delivery_note(order2.name))
		note2.submit()
		pickup_addr = frappe.get_doc(
			{
				"doctype": "Address",
				"address_title": f"_Test WH {frappe.generate_hash(length=5)}",
				"address_type": "Warehouse",
				"address_line1": "WH Road 1",
				"city": "Kathmandu",
				"country": "Nepal",
				"links": [{"link_doctype": "Company", "link_name": company()}],
			}
		).insert()
		shipment = make_shipment(note2.name)
		shipment.update(
			{
				"pickup_address_name": pickup_addr.name,
				"pickup_date": frappe.utils.today(),
				"pickup_from": "09:00:00",
				"pickup_to": "17:00:00",
				"description_of_content": "Repaired device",
				"value_of_goods": 1000,
			}
		)
		shipment.append("shipment_parcel", {"length": 20, "width": 15, "height": 10, "weight": 2, "count": 1})
		shipment.insert()
		shipment.submit()
		order2.reload()
		self.assertEqual((order2.shipment, order2.workflow_state), (shipment.name, "Sent for Delivery"))
		shipment.db_set({"tracking_status": "Delivered", "status": "Completed"})
		shipment.add_comment("Info", "Carrier confirmed Delivered")
		order2.reload()
		self.assertEqual(order2.workflow_state, "Delivered")
		shipment.cancel()
		order2.reload()
		self.assertEqual((order2.workflow_state, order2.shipment), ("Waiting For Delivery", None))

		# Cancelling Delivery Note never mutates Closed orders.
		order2 = transition(order2, "Mark Delivered", self.manager)
		order2 = transition(order2, "Close", self.manager)
		note2.reload()
		note2.cancel()
		order2.reload()
		self.assertEqual((order2.workflow_state, order2.delivery_note), ("Closed", note2.name))

		# Batch Delivery Note + Trip
		batch, _first = make_batch([DEVICE, DEVICE])
		for unit in get_batch_units(batch):
			self._ready_for_delivery(frappe.get_doc("Overhaul Order", unit.name))
		b_note = frappe.get_doc("Delivery Note", create_batch_delivery_note(batch))
		self.assertEqual(len(b_note.items), 2)
		b_note.submit()
		b_trip = self._make_trip([b_note])
		b_trip.submit()
		b_trip.reload()
		b_trip.delivery_stops[0].visited = 1
		b_trip.save()
		self.assertEqual({u.workflow_state for u in get_batch_units(batch)}, {"Delivered"})


class TestNotFixed(OverhaulTestCase):
	"""Unrepairable and Unserviceable orders are billed for the front desk charge and parts only."""

	def setUp(self):
		self.tech, self.tech_emp = make_technician("notfixed.tech@example.com")
		self.manager = make_user(
			"notfixed.manager@example.com",
			roles=["Maintenance Manager", "Sales User", "Stock Manager", "Accounts User"],
		)
		frappe.db.set_single_value("Overhaul Settings", "front_desk_charge", 200)
		frappe.db.set_single_value("Overhaul Settings", "enable_commission", 1)

	def mark(self, user, order, reason, notes=None):
		frappe.set_user(user)
		try:
			mark_not_fixed(order.name, reason, notes)
		finally:
			frappe.set_user("Administrator")
		return frappe.get_doc("Overhaul Order", order.name)

	def test_commission_follows_the_repair_line_as_billed(self):
		# The price comes from the Item; a different price for one job is set on the invoice line.
		order = complete_repair(make_order(), self.tech)
		invoice = frappe.get_doc("Sales Invoice", create_sales_invoice(order.name))
		repair = [row for row in invoice.items if row.item_code == SERVICE_ITEM]
		self.assertEqual(
			[(row.rate, row.overhaul_order) for row in repair], [(TEST_REPAIR_PRICE, order.name)]
		)
		repair[0].rate = 2000
		invoice.save()
		frappe.get_doc("Overhaul Order", order.name).save()
		self.assertEqual(
			frappe.db.get_value("Overhaul Order", order.name, "accepted_technician_commission"), 0
		)
		invoice.submit()
		order = frappe.get_doc("Overhaul Order", order.name)
		order.save()
		rate = get_commission_rates_for_employee(self.tech_emp)[0]
		self.assertTrue(rate)
		self.assertEqual(order.accepted_technician_commission, 2000 * rate / 100)

	def test_technician_marks_a_repair_unrepairable_and_it_is_billed_without_repair_charge(self):
		order = make_order()
		order.append("items", {"stock_action": "Request Material", "item_code": PART_ITEM, "qty": 1})
		order.save()
		order = transition(order, "Submit to Queue", "Administrator")
		order = transition(order, "Accept Order", self.tech)
		frappe.set_user(self.tech)
		try:
			start_work_log(order.name)
		finally:
			frappe.set_user("Administrator")

		self.assertRaises(frappe.ValidationError, self.mark, self.tech, order, "")
		self.assertRaises(frappe.ValidationError, self.mark, self.tech, order, "Other")
		self.assertRaises(frappe.ValidationError, self.mark, self.tech, order, "Broken Screen")
		self.assertRaises(frappe.ValidationError, self.mark, self.tech, order, "Other", "<p> </p>")
		self.assertRaises(frappe.ValidationError, transition, order, "Mark Unrepairable", self.tech)
		tampered = frappe.get_doc("Overhaul Order", order.name)
		tampered.not_fixed_reason = "Not Economical"
		self.assertRaises(frappe.PermissionError, tampered.save)

		order = self.mark(self.tech, order, "Not Economical")
		self.assertEqual(order.workflow_state, "Unrepairable")
		self.assertEqual(order.not_fixed_reason, "Not Economical")
		self.assertTrue(all(row.ended_at for row in order.work_logs))
		self.assertEqual(order.accepted_technician_commission, 0)
		self.assertEqual(order.accepted_technician, self.tech_emp)

		order = transition(order, "Proceed to Billing", self.tech)
		self.assertEqual(order.workflow_state, "Ready to Bill")
		invoice = frappe.get_doc("Sales Invoice", create_sales_invoice(order.name))
		self.assertEqual([row.rate for row in invoice.items], [200, PART_RATE])
		self.assertEqual(invoice.total, order.total_amount)

	def test_manager_marks_an_open_service_order_unserviceable(self):
		order = transition(make_order(order_type="Service"), "Submit to Queue", "Administrator")
		self.assertRaises(frappe.ValidationError, self.mark, self.tech, order, "Customer Declined")

		order = self.mark(self.manager, order, "Other", "Model is discontinued")
		self.assertEqual(order.workflow_state, "Unserviceable")
		self.assertEqual(order.resolution_notes, "Model is discontinued")
		self.assertIsNone(order.accepted_technician)
