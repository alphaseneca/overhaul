"""Test bootstrap and factories.

`before_tests` gives the site a company and a neutral catalogue. The factories
create whatever else a test needs, so no test depends on existing site data.
"""

import frappe
from frappe.model.workflow import apply_workflow
from frappe.tests import IntegrationTestCase
from frappe.utils import getdate, nowdate

TEST_COMPANY = "_Test Overhaul Company"
TEST_ABBR = "_TOC"
TEST_DEVICE_TYPE = "_Test Device Type"
TEST_DEVICE_CATEGORY = "_Test Device Category"
TEST_REPAIR_PRICE = 1500
TEST_ITEM_GROUP = "_Test Overhaul Items"
SERVICE_ITEM = "_Test Repair Service"
PART_ITEM = "_Test Spare Part"
PART_RATE = 250
PART_RETAIL_RATE = 400


class OverhaulTestCase(IntegrationTestCase):
	"""Each test runs in its own transaction and leaves nothing behind."""

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()
		super().tearDown()


# The permissions docs/roles.md asks a site owner to set in Role Permissions Manager.
# Overhaul never sets them itself; tests set them so the documented setup is what gets tested.
DOCUMENTED_PERMISSIONS = (
	("Sales Invoice", "Sales User", ("read",)),
	("Material Request", "Sales User", ("read",)),
	("Employee", "Sales User", ("select", "no read")),
	("Brand", "Sales User", ("create",)),
	("Customer", "Maintenance User", ("read",)),
	("Brand", "Maintenance User", ("read",)),
	("Employee", "Maintenance User", ("select", "no read")),
	("Customer", "Maintenance Manager", ("read", "write", "create")),
	("Address", "Maintenance Manager", ("read", "write", "create")),
	("Brand", "Maintenance Manager", ("read", "create")),
	("Employee", "Maintenance Manager", ("select", "no read")),
	("Material Request", "Maintenance Manager", ("read",)),
	("Stock Entry", "Maintenance Manager", ("read",)),
	("Delivery Note", "Maintenance Manager", ("read",)),
	("Sales Invoice", "Maintenance Manager", ("read",)),
	("Delivery Trip", "Maintenance Manager", ("read", "write", "create")),
	("Shipment", "Maintenance Manager", ("read", "write", "create")),
	("Address", "Stock User", ("read",)),
	("Address", "Delivery User", ("read",)),
	("Customer", "Customer", ("read",)),
	("Address", "Customer", ("read", "write", "create")),
	("Brand", "Customer", ("read",)),
)


def before_tests():
	frappe.clear_cache()
	frappe.set_user("Administrator")
	from overhaul.overhaul.technician import ensure_technician_groups
	from overhaul.setup.workflow import ensure_workflow

	ensure_technician_groups()
	ensure_workflow()
	set_documented_permissions()
	ensure_company()
	ensure_test_catalog()
	frappe.db.commit()


def set_documented_permissions():
	from frappe.permissions import add_permission, update_permission_property

	for doctype, role, rights in DOCUMENTED_PERMISSIONS:
		add_permission(doctype, role, 0)
		for right in rights:
			if right == "no read":
				# add_permission grants read; Employee records hold bank and salary details.
				update_permission_property(doctype, role, 0, "read", 0)
			else:
				update_permission_property(doctype, role, 0, right, 1)


def ensure_company():
	if frappe.db.get_single_value("Global Defaults", "default_company"):
		return

	from frappe.desk.page.setup_wizard.setup_wizard import setup_complete

	year = getdate().year
	setup_complete(
		{
			"language": "English",
			"country": "Nepal",
			"timezone": "Asia/Kathmandu",
			"currency": "NPR",
			"full_name": "Test Administrator",
			"email": "test@example.com",
			"password": "test",
			"company_name": TEST_COMPANY,
			"company_abbr": TEST_ABBR,
			"chart_of_accounts": "Standard",
			"fy_start_date": f"{year}-01-01",
			"fy_end_date": f"{year}-12-31",
		}
	)


def company():
	return frappe.db.get_single_value("Global Defaults", "default_company")


def stores_warehouse():
	return frappe.db.get_value("Warehouse", {"company": company(), "is_group": 0, "warehouse_name": "Stores"})


def ensure_test_catalog():
	_ensure(
		"Item Group",
		TEST_ITEM_GROUP,
		{"item_group_name": TEST_ITEM_GROUP, "parent_item_group": "All Item Groups"},
	)
	_ensure(
		"Item",
		SERVICE_ITEM,
		{
			"item_code": SERVICE_ITEM,
			"item_group": TEST_ITEM_GROUP,
			"stock_uom": "Nos",
			"is_stock_item": 0,
			"standard_rate": TEST_REPAIR_PRICE,
		},
	)
	set_item_rate(
		SERVICE_ITEM, TEST_REPAIR_PRICE, frappe.db.get_single_value("Selling Settings", "selling_price_list")
	)
	_ensure(
		"Item",
		PART_ITEM,
		{
			"item_code": PART_ITEM,
			"item_group": TEST_ITEM_GROUP,
			"stock_uom": "Nos",
			"is_stock_item": 1,
			"standard_rate": PART_RETAIL_RATE,
			"valuation_rate": 100,
		},
	)
	from overhaul.setup.install import _ensure_parts_price_list

	price_list = _ensure_parts_price_list()
	if frappe.db.get_single_value("Overhaul Settings", "parts_price_list") != price_list:
		frappe.db.set_single_value("Overhaul Settings", "parts_price_list", price_list)
	set_parts_rate(PART_ITEM, PART_RATE)
	_ensure(
		"Item Group",
		TEST_DEVICE_CATEGORY,
		{
			"item_group_name": TEST_DEVICE_CATEGORY,
			"parent_item_group": "All Item Groups",
			"is_group": 1,
			"overhaul_device": 1,
		},
	)
	if frappe.db.get_value("Item Group", TEST_DEVICE_TYPE, "parent_item_group") not in (
		None,
		TEST_DEVICE_CATEGORY,
	):
		# Sites made before devices needed a category hold the test device at the top.
		device = frappe.get_doc("Item Group", TEST_DEVICE_TYPE)
		device.parent_item_group = TEST_DEVICE_CATEGORY
		device.save()
	_ensure(
		"Item Group",
		TEST_DEVICE_TYPE,
		{
			"item_group_name": TEST_DEVICE_TYPE,
			"parent_item_group": TEST_DEVICE_CATEGORY,
			"overhaul_device": 1,
			"overhaul_repair_item": SERVICE_ITEM,
			"overhaul_service_item": SERVICE_ITEM,
		},
	)
	dev_fields = frappe.db.get_value(
		"Item Group",
		TEST_DEVICE_TYPE,
		["overhaul_device", "overhaul_repair_item", "overhaul_service_item"],
		as_dict=True,
	)
	if dev_fields != {
		"overhaul_device": 1,
		"overhaul_repair_item": SERVICE_ITEM,
		"overhaul_service_item": SERVICE_ITEM,
	}:
		frappe.db.set_value(
			"Item Group",
			TEST_DEVICE_TYPE,
			{
				"overhaul_device": 1,
				"overhaul_repair_item": SERVICE_ITEM,
				"overhaul_service_item": SERVICE_ITEM,
			},
		)
	warehouse = stores_warehouse()
	if warehouse:
		if frappe.db.get_single_value("Overhaul Settings", "in_house_parts_warehouse") != warehouse:
			frappe.db.set_single_value("Overhaul Settings", "in_house_parts_warehouse", warehouse)
		if frappe.db.get_single_value("Overhaul Settings", "on_site_parts_warehouse") != warehouse:
			frappe.db.set_single_value("Overhaul Settings", "on_site_parts_warehouse", warehouse)
	return TEST_DEVICE_TYPE, SERVICE_ITEM


def set_parts_rate(item_code, rate):
	set_item_rate(item_code, rate, frappe.db.get_single_value("Overhaul Settings", "parts_price_list"))


def set_item_rate(item_code, rate, price_list):
	name = frappe.db.get_value("Item Price", {"item_code": item_code, "price_list": price_list})
	if name:
		if frappe.db.get_value("Item Price", name, "price_list_rate") != rate:
			frappe.db.set_value("Item Price", name, "price_list_rate", rate)
	else:
		frappe.get_doc(
			{
				"doctype": "Item Price",
				"item_code": item_code,
				"price_list": price_list,
				"price_list_rate": rate,
			}
		).insert(ignore_permissions=True)


def _ensure(doctype, name, values):
	if not frappe.db.exists(doctype, name):
		frappe.get_doc({"doctype": doctype, **values}).insert(ignore_permissions=True)
	return name


def make_user(email, roles=(), role_profile=None, user_type="System User"):
	if frappe.db.exists("User", email):
		user = frappe.get_doc("User", email)
	else:
		user = frappe.new_doc("User")
		user.update({"email": email, "first_name": email.split("@")[0], "send_welcome_email": 0})
	user.user_type = user_type
	if role_profile:
		user.set("role_profiles", [{"role_profile": role_profile}])
	else:
		user.set("role_profiles", [])
		user.set("roles", [{"role": role} for role in roles])
	user.save(ignore_permissions=True)
	return user.name


def _add_to_employee_group(group_name, employee, user_id):
	if not frappe.db.exists("Employee Group", group_name):
		frappe.get_doc({"doctype": "Employee Group", "employee_group_name": group_name}).insert(
			ignore_permissions=True
		)
	if not frappe.db.exists("Employee Group Table", {"parent": group_name, "employee": employee}):
		doc = frappe.get_doc("Employee Group", group_name)
		doc.append("employee_list", {"employee": employee, "user_id": user_id})
		doc.save(ignore_permissions=True)


def make_employee(
	user,
	technician=False,
	service_mode="All",
	grade="G2 — Developing",
	designation="Electronics Technician II",
):
	name = frappe.db.get_value("Employee", {"user_id": user})
	employee = frappe.get_doc("Employee", name) if name else frappe.new_doc("Employee")
	emp_dict = {
		"first_name": user.split("@")[0],
		"user_id": user,
		"company": company(),
		"gender": "Other",
		"date_of_birth": "1995-01-01",
		"date_of_joining": "2024-01-01",
		"status": "Active",
		"grade": make_grade(grade) if grade and frappe.db.exists("DocType", "Employee Grade") else None,
		"designation": make_designation(designation) if designation else None,
	}

	employee.update(emp_dict)
	employee.save(ignore_permissions=True)
	emp_name = employee.name
	if technician:
		from overhaul.overhaul.technician import IN_HOUSE_GROUP, ON_SITE_GROUP

		if service_mode in ("All", "In-House"):
			_add_to_employee_group(IN_HOUSE_GROUP, emp_name, user)
		if service_mode in ("All", "On-Site"):
			_add_to_employee_group(ON_SITE_GROUP, emp_name, user)
	return emp_name


# Test commission rates on Designation: (direct %, assisted %) on the billed repair or service.
DESIGNATION_RATES = {
	"Electronics Technician I": (10, 3),
	"Electronics Technician II": (15, 5),
	"Electronics Technician III": (20, 7),
	"Senior Electronics Technician": (25, 10),
	"Lead Electronics Technician": (30, 12),
	"Mechanical Technician I": (10, 3),
	"Mechanical Technician II": (15, 5),
	"Mechanical Technician III": (20, 7),
	"Senior Mechanical Technician": (25, 10),
	"Lead Mechanical Technician": (30, 12),
	"Software Engineer II": (0, 0),
	"Electronics Engineer II": (0, 0),
}


def make_designation(designation):
	direct, assisted = DESIGNATION_RATES.get(designation, (0, 0))
	if not frappe.db.exists("Designation", designation):
		doc_data = {
			"doctype": "Designation",
			"designation_name": designation,
		}
		if frappe.db.has_column("Designation", "overhaul_accepted_technician_commission_percent"):
			doc_data["overhaul_accepted_technician_commission_percent"] = direct
			doc_data["overhaul_assistant_technician_commission_percent"] = assisted
		frappe.get_doc(doc_data).insert(ignore_permissions=True)
	elif frappe.db.has_column("Designation", "overhaul_accepted_technician_commission_percent"):
		frappe.db.set_value(
			"Designation",
			designation,
			{
				"overhaul_accepted_technician_commission_percent": direct,
				"overhaul_assistant_technician_commission_percent": assisted,
			},
		)
	return designation


def make_grade(grade):
	if not frappe.db.exists("Employee Grade", grade):
		frappe.get_doc({"doctype": "Employee Grade", "__newname": grade}).insert(ignore_permissions=True)
	return grade


def make_technician(
	email,
	service_mode="All",
	grade="G2 — Developing",
	designation="Electronics Technician II",
):
	roles = ["Maintenance User"]
	if frappe.db.exists("Role", "Employee Self Service"):  # an HRMS role
		roles.append("Employee Self Service")
	user = make_user(email, roles=roles)
	return user, make_employee(
		user, technician=True, service_mode=service_mode, grade=grade, designation=designation
	)


def make_customer(name="_Test Overhaul Customer", customer_type="Individual", with_address=True):
	if not frappe.db.exists("Customer", name):
		frappe.get_doc({"doctype": "Customer", "customer_name": name, "customer_type": customer_type}).insert(
			ignore_permissions=True
		)
	if with_address and not frappe.db.exists("Dynamic Link", {"link_name": name, "parenttype": "Address"}):
		make_address(name)
	return name


def make_address(customer, title=None):
	address = frappe.get_doc(
		{
			"doctype": "Address",
			"address_title": title or customer,
			"address_type": "Shipping",
			"address_line1": "Ward 4, Baneshwor",
			"city": "Kathmandu",
			"country": "Nepal",
			"is_shipping_address": 1,
			"links": [{"link_doctype": "Customer", "link_name": customer}],
		}
	).insert(ignore_permissions=True)
	return address.name


def make_order(**values):
	ensure_test_catalog()
	order = frappe.get_doc(
		{
			"doctype": "Overhaul Order",
			"customer": values.pop("customer", None) or make_customer(),
			"device": TEST_DEVICE_TYPE,
			"order_type": "Repair",
			"service_mode": "In-House",
			"delivery_to_customer": values.pop("delivery_to_customer", 1),
			"issue_description": "Does not power on",
			"intake_date": nowdate(),
			**values,
		}
	)
	order.insert(ignore_permissions=True)
	return order


def receive_stock(item_code=PART_ITEM, qty=10):
	entry = frappe.get_doc(
		{
			"doctype": "Stock Entry",
			"stock_entry_type": "Material Receipt",
			"company": company(),
			"items": [
				{"item_code": item_code, "qty": qty, "t_warehouse": stores_warehouse(), "basic_rate": 100}
			],
		}
	)
	entry.insert(ignore_permissions=True)
	entry.submit()


def transition(order, action, user):
	"""Apply a workflow action as a given user, then return the reloaded order."""
	previous = frappe.session.user
	frappe.set_user(user)
	try:
		apply_workflow(frappe.get_doc("Overhaul Order", order.name), action)
	finally:
		frappe.set_user(previous)
	return frappe.get_doc("Overhaul Order", order.name)


def log_work(order, user):
	from overhaul.overhaul.work_log import end_work_log, start_work_log

	previous = frappe.session.user
	frappe.set_user(user)
	try:
		start_work_log(order.name)
		end_work_log(order.name, work_description="Replaced the faulty part")
	finally:
		frappe.set_user(previous)
	return frappe.get_doc("Overhaul Order", order.name)


def complete_repair(order, technician_user, manager_user="Administrator"):
	"""Move an order from Draft to Ready to Bill."""
	order = transition(order, "Submit to Queue", manager_user)
	order = transition(order, "Accept Order", technician_user)
	order = log_work(order, technician_user)
	order = transition(order, "Repair/Service Completed", technician_user)
	return transition(order, "Proceed to Billing", technician_user)
