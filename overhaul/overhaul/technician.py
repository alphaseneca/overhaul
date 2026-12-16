"""Technician lookup and eligibility based on native ERPNext roles and Employee Groups."""

import frappe
from frappe import _

IN_HOUSE_GROUP = "In-House Technicians"
ON_SITE_GROUP = "On-Site Technicians"


def ensure_technician_groups():
	"""Ensure standard Employee Groups exist for In-House and On-Site work."""
	for group_name in (IN_HOUSE_GROUP, ON_SITE_GROUP):
		if not frappe.db.exists("Employee Group", group_name):
			frappe.get_doc(
				{
					"doctype": "Employee Group",
					"employee_group_name": group_name,
				}
			).insert(ignore_permissions=True)


def get_employee_for_user(user=None):
	"""Return the active Employee linked to the user."""
	user = user or frappe.session.user
	return frappe.db.get_value("Employee", {"user_id": user, "status": "Active"}, "name")


def is_maintenance_user(user=None):
	"""Check if the user has the native Maintenance User or Manager role."""
	user = user or frappe.session.user
	if user == "Administrator":
		return True
	roles = frappe.get_roles(user)
	return "Maintenance User" in roles or "Maintenance Manager" in roles


def get_technician_service_modes(employee):
	"""Return set of service modes ('In-House', 'On-Site') this employee belongs to via Employee Groups."""
	if not employee:
		return set()
	groups = frappe.get_all(
		"Employee Group Table",
		filters={"employee": employee},
		pluck="parent",
	)
	modes = set()
	if IN_HOUSE_GROUP in groups:
		modes.add("In-House")
	if ON_SITE_GROUP in groups:
		modes.add("On-Site")
	return modes


def validate_employee_is_technician(employee, service_mode=None):
	"""Validate that the employee is an active technician with a designation and a technician group."""
	profile = frappe.db.get_value(
		"Employee",
		employee,
		["name", "user_id", "status", "designation", "employee_name"],
		as_dict=True,
	)
	if not profile or profile.status != "Active":
		frappe.throw(_("Employee {0} is not active.").format(employee))

	if not profile.user_id:
		frappe.throw(_("Employee {0} has no linked User account.").format(employee))

	if not frappe.db.get_value("User", profile.user_id, "enabled"):
		frappe.throw(_("User account {0} for Employee {1} is disabled.").format(profile.user_id, employee))

	if not is_maintenance_user(profile.user_id):
		frappe.throw(_("Employee {0} is not assigned the standard Maintenance User role.").format(employee))

	# Commission level check: Must have a Designation assigned
	from overhaul.overhaul.commission import is_commission_enabled

	if is_commission_enabled() and not profile.designation:
		frappe.throw(
			_(
				"Employee {0} has no Designation assigned. Please ask the Human Resources department to assign a Designation before taking jobs."
			).format(profile.employee_name or employee)
		)

	# Service mode group check: Must belong to the corresponding Employee Group
	if service_mode:
		modes = get_technician_service_modes(employee)
		if not modes:
			frappe.throw(
				_(
					"Employee {0} is not assigned to any technician Employee Group. Please ask the Human Resources department to add them to In-House Technicians or On-Site Technicians."
				).format(profile.employee_name or employee)
			)
		if service_mode not in modes:
			target_group = IN_HOUSE_GROUP if service_mode == "In-House" else ON_SITE_GROUP
			frappe.throw(
				_(
					"Employee {0} is not assigned to the {1} group. Please ask the Human Resources department to add them to the Employee Group."
				).format(profile.employee_name or employee, target_group)
			)

	return profile


def handles_service_mode(modes_or_employee, order_mode):
	"""Check if the employee can handle the order's service mode."""
	if isinstance(modes_or_employee, (set, list, tuple)):
		return order_mode in modes_or_employee
	modes = get_technician_service_modes(modes_or_employee)
	return order_mode in modes


def get_compatible_technicians(order):
	"""Active technicians with Maintenance User role who belong to the order's service mode group."""
	order_mode = order.get("service_mode") or "In-House"
	target_group = IN_HOUSE_GROUP if order_mode == "In-House" else ON_SITE_GROUP

	group_table = frappe.qb.DocType("Employee Group Table")
	employee = frappe.qb.DocType("Employee")
	user = frappe.qb.DocType("User")
	has_role = frappe.qb.DocType("Has Role")

	query = (
		frappe.qb.from_(employee)
		.join(group_table)
		.on(group_table.employee == employee.name)
		.join(user)
		.on(user.name == employee.user_id)
		.join(has_role)
		.on(has_role.parent == user.name)
		.select(
			employee.name.as_("employee"),
			employee.employee_name,
			employee.user_id,
			employee.cell_number,
		)
		.distinct()
		.where(employee.status == "Active")
		.where(user.enabled == 1)
		.where(group_table.parent == target_group)
		.where(has_role.role.isin(["Maintenance User", "Maintenance Manager"]))
	)
	return query.run(as_dict=True)


@frappe.whitelist(methods=["GET", "POST"])
@frappe.validate_and_sanitize_search_inputs
def technician_query(doctype: str, txt: str, searchfield: str, start: int, page_len: int, filters: dict):
	"""Link query for accepted_technician and assistant_technician."""
	frappe.has_permission("Employee", "select", throw=True)
	service_mode = filters.get("service_mode") if isinstance(filters, dict) else None
	target_group = None
	if service_mode:
		target_group = IN_HOUSE_GROUP if service_mode == "In-House" else ON_SITE_GROUP

	employee = frappe.qb.DocType("Employee")
	user = frappe.qb.DocType("User")
	has_role = frappe.qb.DocType("Has Role")

	query = (
		frappe.qb.from_(employee)
		.join(user)
		.on(user.name == employee.user_id)
		.join(has_role)
		.on(has_role.parent == user.name)
		.select(employee.name, employee.employee_name)
		.distinct()
		.where(employee.status == "Active")
		.where(user.enabled == 1)
		.where(has_role.role.isin(["Maintenance User", "Maintenance Manager"]))
	)

	if target_group:
		group_table = frappe.qb.DocType("Employee Group Table")
		query = (
			query.join(group_table)
			.on(group_table.employee == employee.name)
			.where(group_table.parent == target_group)
		)

	if txt:
		query = query.where(employee.name.like(f"%{txt}%") | employee.employee_name.like(f"%{txt}%"))

	return query.orderby(employee.employee_name).limit(page_len).offset(start).run()
