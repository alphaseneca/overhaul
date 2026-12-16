"""What each persona can and cannot do."""

import frappe
from frappe.client import get as client_get
from frappe.desk.form import assign_to

from overhaul.overhaul.access import has_app_permission, validate_order_links
from overhaul.overhaul.assignment import release_order
from overhaul.overhaul.parts import create_material_request
from overhaul.overhaul.permissions import (
	get_website_customer,
	is_technician_only,
	is_website_customer,
	limit_order_web_form,
	website_device_query,
)
from overhaul.overhaul.portal import get_order
from overhaul.overhaul.pricing import get_device_charge
from overhaul.overhaul.queries import (
	device_category_query,
	device_query,
	parts_item_query,
)
from overhaul.overhaul.technician import technician_query
from overhaul.tests.utils import (
	PART_ITEM,
	SERVICE_ITEM,
	TEST_DEVICE_TYPE,
	TEST_SERVICE_CHARGE,
	OverhaulTestCase,
	log_work,
	make_address,
	make_customer,
	make_order,
	make_technician,
	make_user,
	transition,
)

PRICED_DOCTYPES = ("Material Request", "Stock Entry", "Sales Invoice", "Delivery Note")


class PersonaTestCase(OverhaulTestCase):
	def assertCan(self, user, ptype, doctype, allowed=True):
		frappe.set_user(user)
		try:
			result = bool(frappe.has_permission(doctype, ptype))
		finally:
			frappe.set_user("Administrator")
		self.assertEqual(result, allowed, f"{user} {ptype} {doctype}: expected {allowed}")

	def make_website_customer(self, email, customer_name):
		user = make_user(email, roles=["Customer"], user_type="Website User")
		customer = make_customer(customer_name, customer_type="Company")
		doc = frappe.get_doc("Customer", customer)
		if not any(row.user == user for row in doc.portal_users):
			doc.append("portal_users", {"user": user})
			doc.save(ignore_permissions=True)
		return user, customer


class TestRBAC(PersonaTestCase):
	def setUp(self):
		self.front_desk = make_user("rbac.fd@example.com", roles=["Sales User"])
		self.tech = make_user("rbac.tech@example.com", roles=["Maintenance User"])
		self.manager = make_user(
			"rbac.mgr@example.com",
			roles=["Maintenance Manager", "Sales User", "Stock Manager", "Accounts User"],
		)
		self.stores = make_user("rbac.stores@example.com", roles=["Stock User"])

	def test_desk_role_permissions_sysmgr_exclusion_and_app_tile(self):
		self.assertEqual(frappe.db.get_value("Role", "Customer", "desk_access"), 0)

		for doctype in ("Customer", "Address", "Contact", "Overhaul Order"):
			self.assertCan(self.front_desk, "create", doctype)
		self.assertCan(self.front_desk, "read", "Sales Invoice")
		self.assertCan(self.front_desk, "create", "Sales Invoice", allowed=False)
		self.assertCan(self.front_desk, "create", "Stock Entry", allowed=False)
		self.assertCan(self.front_desk, "create", "Sales Order")
		self.assertCan(self.front_desk, "create", "Purchase Order", allowed=False)

		accounts = make_user("rbac.accounts@example.com", roles=["Accounts User"])
		self.assertCan(accounts, "create", "Sales Invoice")
		self.assertCan(self.manager, "create", "Sales Invoice")
		self.assertCan(self.stores, "create", "Stock Entry")
		self.assertCan(self.stores, "create", "Material Request")
		for role in ("Stock User", "Delivery User"):
			self.assertCan(
				make_user(f"rbac.{role.split()[0].lower()}@example.com", roles=[role]), "read", "Address"
			)

		for doctype in PRICED_DOCTYPES:
			self.assertCan(self.manager, "read", doctype)
			self.assertCan(self.tech, "read", doctype, allowed=False)

		# System Manager holding Maintenance User or Customer is not trapped.
		sys_tech = make_user(
			"rbac.sys.tech@example.com", roles=["System Manager", "Maintenance User", "Customer"]
		)
		self.assertFalse(is_technician_only(sys_tech))
		self.assertFalse(is_website_customer(sys_tech))

		for user, expected in ((self.tech, True), (self.stores, False)):
			frappe.set_user(user)
			try:
				self.assertEqual(has_app_permission(), expected, user)
			finally:
				frappe.set_user("Administrator")

	def test_technician_price_and_item_isolation(self):
		self.assertCan(self.tech, "write", "Overhaul Order")
		self.assertCan(self.tech, "create", "Overhaul Order", allowed=False)

		item_meta = frappe.get_meta("Overhaul Order Item")
		self.assertFalse(
			[f.fieldname for f in item_meta.fields if (f.fetch_from or "").startswith("item_code.")]
		)
		self.assertEqual(item_meta.get_field("rate").permlevel, 1)

		meta = frappe.get_meta("Overhaul Order")
		self.assertNotIn(1, meta.get_permlevel_access("read", user=self.tech))
		self.assertIn(1, meta.get_permlevel_access("read", user=self.manager))
		for fieldname in (
			"front_desk_charge",
			"service_charge",
			"accepted_technician_commission",
			"assistant_technician_commission",
		):
			self.assertEqual(meta.get_field(fieldname).permlevel, 1, fieldname)

		order = make_order()
		order.append("items", {"stock_action": "Request Material", "item_code": PART_ITEM, "qty": 1})
		order.save()
		self.assertEqual(order.items[0].item_name, frappe.db.get_value("Item", PART_ITEM, "item_name"))

	def test_technician_and_assistant_tamper_guards(self):
		tech_user, tech_emp = make_technician("rbac.tamper.tech@example.com")
		assist_user, assist_emp = make_technician("rbac.tamper.assist@example.com")

		order = transition(make_order(), "Submit to Queue", "Administrator")
		order = transition(order, "Accept Order", tech_user)
		order.assistant_technician = assist_emp
		order.append("items", {"stock_action": "Request Material", "item_code": PART_ITEM, "qty": 1})
		order.append(
			"release_logs",
			{"employee": tech_emp, "release_reason": "Other", "released_at": frappe.utils.now_datetime()},
		)
		order.flags.overhaul_logs_written_by_server = True
		order.save()
		order = log_work(order, tech_user)

		frappe.set_user(tech_user)
		try:
			# Charges and part rates are at permission level 1: Frappe puts back the saved values.
			charges = (order.service_charge, order.front_desk_charge, order.items[0].rate)
			doc = frappe.get_doc("Overhaul Order", order.name)
			doc.service_charge, doc.front_desk_charge, doc.items[0].rate = 500000, 99999, 1
			doc.save()
			doc.reload()
			self.assertEqual((doc.service_charge, doc.front_desk_charge, doc.items[0].rate), charges)

			# The desk sends a Maintenance User no level 1 fields; saving the form still works.
			doc = frappe.get_doc("Overhaul Order", order.name)
			doc.service_charge = doc.front_desk_charge = doc.items[0].rate = None
			doc.diagnosis_notes = "Compressor relay faulty"
			doc.save()
			doc.reload()
			self.assertEqual((doc.service_charge, doc.front_desk_charge, doc.items[0].rate), charges)

			for mutator in (
				lambda d: setattr(d, "accepted_technician", assist_emp),
				lambda d: d.set("release_logs", []),
				lambda d: d.append(
					"work_logs", {"started_at": "2026-01-01 08:00:00", "ended_at": "2026-01-05 08:00:00"}
				),
				lambda d: setattr(d.work_logs[0], "ended_at", "2026-01-05 08:00:00"),
			):
				doc = frappe.get_doc("Overhaul Order", order.name)
				mutator(doc)
				self.assertRaises(frappe.PermissionError, doc.save)

			unchanged = frappe.get_doc("Overhaul Order", order.name)
			unchanged.diagnosis_notes = "Checked the power board"
			unchanged.save()
		finally:
			frappe.set_user("Administrator")

		# Assistant technician cannot overwrite accepted_technician via REST/save.
		frappe.set_user(assist_user)
		try:
			doc = frappe.get_doc("Overhaul Order", order.name)
			doc.accepted_technician = assist_emp
			self.assertRaises(frappe.PermissionError, doc.save)
		finally:
			frappe.set_user("Administrator")

	def test_technicians_leave_an_order_only_through_release(self):
		tech_user, tech_emp = make_technician("rbac.keep.tech@example.com")
		assist_user, assist_emp = make_technician("rbac.keep.assist@example.com")
		order = transition(make_order(), "Submit to Queue", "Administrator")
		order = transition(order, "Accept Order", tech_user)

		# The accepted technician adds and removes the assistant; the assistant cannot leave.
		self.save_as(tech_user, order.name, assistant_technician=assist_emp)
		self.assertRaises(
			frappe.PermissionError, self.save_as, assist_user, order.name, assistant_technician=None
		)
		self.save_as(tech_user, order.name, assistant_technician=None)
		self.assertEqual(self.todo_status(order.name, assist_user), "Cancelled")
		self.save_as(tech_user, order.name, assistant_technician=assist_emp)

		# Nobody ends a technician's to-do on its own, nor changes the technician directly.
		todo = self.todo_name(order.name, tech_user)
		frappe.set_user(tech_user)
		try:
			self.assertRaises(
				frappe.PermissionError, assign_to.remove, "Overhaul Order", order.name, tech_user
			)
			self.assertRaises(
				frappe.PermissionError, assign_to.close, "Overhaul Order", order.name, tech_user
			)
		finally:
			frappe.set_user("Administrator")
		self.assertRaises(frappe.PermissionError, frappe.delete_doc, "ToDo", todo)
		reassigned = frappe.get_doc("ToDo", todo)
		reassigned.allocated_to = self.manager
		self.assertRaises(frappe.PermissionError, reassigned.save)
		self.assertRaises(
			frappe.PermissionError, self.save_as, self.manager, order.name, accepted_technician=assist_emp
		)
		self.assertEqual(self.todo_status(order.name, tech_user), "Open")

		# A manager takes the technician off with Release; the log names both.
		frappe.set_user(self.manager)
		try:
			release_order(order.name, "Wrong Assignment")
		finally:
			frappe.set_user("Administrator")
		order.reload()
		self.assertEqual(order.workflow_state, "Open")
		self.assertIsNone(order.accepted_technician)
		self.assertEqual(
			(order.release_logs[-1].employee, order.release_logs[-1].released_by), (tech_emp, self.manager)
		)
		self.assertEqual(self.todo_status(order.name, tech_user), "Cancelled")
		self.assertEqual(self.todo_status(order.name, assist_user), "Cancelled")

		# The technician's own Release records the technician.
		order = transition(order, "Accept Order", tech_user)
		frappe.set_user(tech_user)
		try:
			release_order(order.name, "Customer Request")
		finally:
			frappe.set_user("Administrator")
		order.reload()
		self.assertEqual(order.release_logs[-1].released_by, tech_user)

	def save_as(self, user, order_name, **values):
		frappe.set_user(user)
		try:
			doc = frappe.get_doc("Overhaul Order", order_name)
			doc.update(values)
			doc.save()
		finally:
			frappe.set_user("Administrator")

	def todo_name(self, order_name, user):
		return frappe.db.get_value(
			"ToDo",
			{"reference_type": "Overhaul Order", "reference_name": order_name, "allocated_to": user},
			order_by="creation desc",
		)

	def todo_status(self, order_name, user):
		return frappe.db.get_value("ToDo", self.todo_name(order_name, user), "status")

	def test_query_and_employee_guards(self):
		for role in ("Sales User", "Maintenance User", "Maintenance Manager"):
			user = make_user(f"rbac.audit.{frappe.scrub(role)}@example.com", roles=[role])
			self.assertCan(user, "read", "Employee", allowed=False)
			self.assertCan(user, "select", "Employee")

		stranger = make_user("rbac.stranger@example.com", user_type="Website User")
		frappe.set_user(stranger)
		try:
			self.assertRaises(frappe.PermissionError, parts_item_query, "Item", "", "name", 0, 20, {})
			self.assertRaises(
				frappe.PermissionError, device_category_query, "Item Group", "", "name", 0, 20, {}
			)
			self.assertRaises(frappe.PermissionError, device_query, "Item Group", "", "name", 0, 20, {})
			self.assertRaises(frappe.PermissionError, get_device_charge, TEST_DEVICE_TYPE)
			self.assertRaises(frappe.PermissionError, technician_query, "Employee", "", "name", 0, 20, {})
		finally:
			frappe.set_user("Administrator")

		frappe.set_user(self.tech)
		try:
			self.assertRaises(frappe.PermissionError, get_device_charge, TEST_DEVICE_TYPE)
			self.assertTrue(isinstance(parts_item_query("Item", "", "name", 0, 20, {}), list))
		finally:
			frappe.set_user("Administrator")

		order = make_order()
		frappe.set_user(make_user("rbac.audit.delivery@example.com", roles=["Delivery User"]))
		try:
			self.assertRaises(frappe.PermissionError, create_material_request, order.name)
		finally:
			frappe.set_user("Administrator")

	def test_device_charge_follows_role_permissions(self):
		from frappe.permissions import add_permission

		# Granting a role the order's charges (permission level 1) in Role Permissions
		# Manager is enough; no role list in code overrides it.
		user = make_user("rbac.charges.auditor@example.com", roles=["Auditor"])
		frappe.set_user(user)
		try:
			self.assertRaises(frappe.PermissionError, get_device_charge, TEST_DEVICE_TYPE)
		finally:
			frappe.set_user("Administrator")
		add_permission("Overhaul Order", "Auditor", 0)
		add_permission("Overhaul Order", "Auditor", 1)
		frappe.set_user(user)
		try:
			self.assertIn("service_charge", get_device_charge(TEST_DEVICE_TYPE))
		finally:
			frappe.set_user("Administrator")

	def test_order_links_and_notifications_security(self):
		order = make_order()
		other_cust = make_customer("_Test Other Audit Customer")
		invoice = frappe.new_doc("Sales Invoice")
		invoice.overhaul_order = order.name
		invoice.customer = other_cust
		self.assertRaises(frappe.PermissionError, validate_order_links, invoice)

		# Changing customer on an existing draft still validates customer match against linked order.
		invoice.customer = order.customer
		invoice.company = frappe.db.get_single_value("Global Defaults", "default_company")
		invoice.append("items", {"item_code": SERVICE_ITEM, "qty": 1, "rate": 100})
		invoice.insert()
		invoice.customer = other_cust
		self.assertRaises(frappe.PermissionError, validate_order_links, invoice)

		frappe.set_user(make_user("rbac.audit.accounts@example.com", roles=["Accounts User"]))
		try:
			new_inv = frappe.new_doc("Sales Invoice")
			new_inv.overhaul_order = order.name
			new_inv.customer = order.customer
			self.assertRaises(frappe.PermissionError, validate_order_links, new_inv)
		finally:
			frappe.set_user("Administrator")

		recipients = frappe.get_all(
			"Notification Recipient",
			filters={"parenttype": "Notification", "receiver_by_role": "Accounts User"},
			pluck="parent",
		)
		order_notifications = set(
			frappe.get_all("Notification", {"document_type": "Overhaul Order"}, pluck="name")
		)
		self.assertFalse(order_notifications & set(recipients))

	def test_portal_customer_isolation_and_web_form(self):
		attacker = make_user(
			"rbac.audit.selfpromote@example.com", roles=["Customer"], user_type="Website User"
		)
		frappe.get_doc(
			{
				"doctype": "Customer",
				"customer_name": "_Test Email Only Website",
				"customer_type": "Company",
				"email_id": attacker,
			}
		).insert(ignore_permissions=True)
		self.assertIsNone(get_website_customer(attacker))

		website_user, website_cust = self.make_website_customer(
			"rbac.website@example.com", "_Test Website Co"
		)
		self.assertTrue(is_website_customer(website_user))
		self.assertEqual(get_website_customer(website_user), website_cust)

		# Listed by a second Customer too: the user still acts for the first one.
		second = make_customer("_Test Website Second Co", customer_type="Company")
		second_doc = frappe.get_doc("Customer", second)
		second_doc.append("portal_users", {"user": website_user})
		second_doc.save(ignore_permissions=True)
		for _ in range(3):
			self.assertEqual(get_website_customer(website_user), website_cust)
		second_doc.reload()
		second_doc.portal_users = []
		second_doc.save(ignore_permissions=True)

		own_order = make_order(customer=website_cust, issue_description="Screen flickers")
		other_cust = make_customer("_Test Foreign Tenant Co")
		other_order = make_order(customer=other_cust)
		own_addr = make_address(website_cust, title="_Test Own Website Addr")
		other_addr = make_address(other_cust, title="_Test Foreign Tenant Addr")
		own_dev = frappe.get_doc(
			{
				"doctype": "Overhaul Customer Device",
				"customer": website_cust,
				"model_name": "Own Unit",
				"serial_number": "OWN-1",
			}
		).insert()
		other_dev = frappe.get_doc(
			{
				"doctype": "Overhaul Customer Device",
				"customer": other_cust,
				"model_name": "Other Unit",
				"serial_number": "OTH-1",
			}
		).insert()

		self.assertRaises(
			frappe.PermissionError, get_order, website_cust, ["in", [own_order.name, other_order.name]]
		)
		self.assertRaises(frappe.PermissionError, get_order, website_cust, other_order.name)
		self.assertEqual(get_order(website_cust, own_order.name).name, own_order.name)

		frappe.set_user(website_user)
		try:
			self.assertRaises(
				frappe.PermissionError,
				frappe.get_doc(
					{"doctype": "Customer", "customer_name": "_Test Forged", "customer_type": "Company"}
				).insert,
			)
			self.assertIn(own_order.name, set(frappe.get_list("Overhaul Order", pluck="name")))
			self.assertNotIn(other_order.name, set(frappe.get_list("Overhaul Order", pluck="name")))
			self.assertFalse(frappe.has_permission("Overhaul Order", "select", doc=other_order.name))
			self.assertFalse(frappe.has_permission("Overhaul Customer Device", "select", doc=other_dev.name))
			self.assertFalse(frappe.has_permission("Customer", "select", doc=other_cust))

			self.assertIn(own_addr, set(frappe.get_list("Address", pluck="name")))
			self.assertNotIn(other_addr, set(frappe.get_list("Address", pluck="name")))
			self.assertFalse(frappe.has_permission("Address", "read", doc=other_addr))

			dev_names = [
				row[0] for row in website_device_query("Overhaul Customer Device", "", "name", 0, 20, {})
			]
			self.assertIn(own_dev.name, dev_names)
			self.assertNotIn(other_dev.name, dev_names)
		finally:
			frappe.set_user("Administrator")

		# Web Form field filtering and permlevel-0 GET masking
		frappe.db.set_value("Overhaul Order", own_order.name, "diagnosis_notes", "Internal webform note")
		web_form = frappe.get_doc("Web Form", {"route": "repair-order"})
		context = frappe._dict(web_form_doc=web_form.as_dict(no_nulls=True))
		frappe.set_user(website_user)
		frappe.form_dict.name = own_order.name
		try:
			web_form.load_form_data(context)
			context.update(limit_order_web_form(context))
			payload = client_get("Overhaul Order", own_order.name)
		finally:
			frappe.form_dict.pop("name", None)
			frappe.set_user("Administrator")
		self.assertNotIn("diagnosis_notes", context.reference_doc)
		self.assertFalse(
			payload.get("work_logs") or payload.get("diagnosis_notes") or payload.get("accepted_technician")
		)

	def test_website_customer_input_sanitization_and_defaults(self):
		website_user, website_cust = self.make_website_customer("rbac.san@example.com", "_Test Sanitize Co")
		own_device = frappe.get_doc(
			{
				"doctype": "Overhaul Customer Device",
				"customer": website_cust,
				"model_name": "Web Unit",
				"serial_number": "PRT-LOCK-1",
			}
		).insert()

		victim = make_customer("_Test Victim Co")
		frappe.set_user(website_user)
		try:
			# Portal user cannot pre-set delivery/followup/shipping fields or forge service_charge.
			order = frappe.get_doc(
				{
					"doctype": "Overhaul Order",
					"customer": victim,
					"device_type": TEST_DEVICE_TYPE,
					"order_type": "Repair",
					"service_mode": "In-House",
					"delivery_to_customer": 1,
					"issue_description": "Does not power on",
					"intake_date": frappe.utils.nowdate(),
					"service_charge": 0.01,
					"delivered_at": "2026-01-01 00:00:00",
					"followup_completed": 1,
					"followup_date": "2026-01-08",
					"delivery_trip": "DT-FAKE",
					"shipment": "SHP-FAKE",
				}
			).insert(ignore_permissions=True, ignore_links=True)
			self.assertEqual((order.customer, order.intake_source), (website_cust, "Website"))
			self.assertEqual(order.service_charge, TEST_SERVICE_CHARGE)
			self.assertIsNone(order.delivered_at)
			self.assertEqual(order.followup_completed, 0)
			self.assertIsNone(order.followup_date)
			self.assertIsNone(order.delivery_trip)
			self.assertIsNone(order.shipment)

			dev = frappe.get_doc("Overhaul Customer Device", own_device.name)
			dev.has_warranty = 1
			self.assertRaises(frappe.PermissionError, dev.save)
		finally:
			frappe.set_user("Administrator")

		forged = '"><img src=x onerror=alert(1)>'
		order2 = make_order(batch_order_id=forged, order_id=forged)
		self.assertNotIn("<", order2.order_id + order2.batch_order_id)

	def test_technician_service_mode_visibility(self):
		in_house, _ = make_technician("vis.inhouse@example.com", service_mode="In-House")
		on_site, _ = make_technician("vis.onsite@example.com", service_mode="On-Site")

		workshop_job = transition(make_order(service_mode="In-House"), "Submit to Queue", "Administrator")
		site_job = transition(make_order(service_mode="On-Site"), "Submit to Queue", "Administrator")
		draft = make_order(service_mode="In-House")

		def visible(user):
			frappe.set_user(user)
			try:
				return set(frappe.get_list("Overhaul Order", pluck="name"))
			finally:
				frappe.set_user("Administrator")

		self.assertEqual(
			visible(in_house) & {workshop_job.name, site_job.name, draft.name}, {workshop_job.name}
		)
		self.assertEqual(visible(on_site) & {workshop_job.name, site_job.name, draft.name}, {site_job.name})

		accepted = transition(workshop_job, "Accept Order", in_house)
		self.assertTrue(frappe.has_permission("Overhaul Order", "write", doc=accepted.name, user=in_house))
		self.assertFalse(frappe.has_permission("Overhaul Order", "read", doc=accepted.name, user=on_site))
		self.assertFalse(frappe.has_permission("Overhaul Order", "read", doc=draft.name, user=in_house))
