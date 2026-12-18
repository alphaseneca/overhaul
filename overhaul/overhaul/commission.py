"""Technician commission.

The primary technician earns their Designation's direct rate on the order's repair or service
line as billed on its submitted Sales Invoice,
an assistant the assisted rate. Commissions are paid through HRMS Additional Salary
once the order reaches the configured state.
"""

import frappe
from frappe import _
from frappe.query_builder.functions import Sum
from frappe.utils import cint, flt, getdate, now_datetime, nowdate

from overhaul.overhaul.access import get_active_company
from overhaul.overhaul.pricing import get_device_billing_context

DEFAULT_SALARY_COMPONENT = "Service Commission"


def get_commission_salary_component():
	"""Return configured salary component name from Overhaul Settings."""
	return (
		frappe.db.get_single_value("Overhaul Settings", "commission_salary_component")
		or DEFAULT_SALARY_COMPONENT
	)


def is_commission_enabled():
	return bool(cint(frappe.db.get_single_value("Overhaul Settings", "enable_commission")))


def get_commission_rates_for_employee(employee):
	"""(direct %, assisted %) from the employee's Designation; 0 when HR has set none."""
	designation = frappe.db.get_value("Employee", employee, "designation") if employee else None
	if not designation:
		return 0.0, 0.0
	direct, assisted = frappe.db.get_value(
		"Designation",
		designation,
		[
			"overhaul_accepted_technician_commission_percent",
			"overhaul_assistant_technician_commission_percent",
		],
	) or (0, 0)
	return flt(direct), flt(assisted)


def commission_base(order) -> float:
	"""The order's repair or service line on its submitted Sales Invoice, in company currency."""
	if order.not_fixed_reason or not order.sales_invoice:
		return 0.0
	if frappe.db.get_value("Sales Invoice", order.sales_invoice, "docstatus") != 1:
		return 0.0
	item = get_device_billing_context(order)["billing_item"]
	if not item:
		return 0.0
	line = frappe.qb.DocType("Sales Invoice Item")
	(total,) = (
		frappe.qb.from_(line)
		.select(Sum(line.base_net_amount))
		.where(
			(line.parent == order.sales_invoice)
			& (line.overhaul_order == order.name)
			& (line.item_code == item)
		)
		.run()[0]
	)
	return flt(total)


def calculate_order_commissions(order):
	"""Calculate and store direct and assisted commission amounts on the order."""
	if not is_commission_enabled():
		order.accepted_technician_commission = 0.0
		order.assistant_technician_commission = 0.0
		return

	billed = commission_base(order)
	if billed <= 0:
		order.accepted_technician_commission = 0.0
		order.assistant_technician_commission = 0.0
		return

	primary_tech = order.get("accepted_technician")
	if primary_tech:
		direct_rate, _ = get_commission_rates_for_employee(primary_tech)
		order.accepted_technician_commission = flt(billed * (direct_rate / 100.0), 2)
	else:
		order.accepted_technician_commission = 0.0

	if order.assistant_technician:
		_, assisted_rate = get_commission_rates_for_employee(order.assistant_technician)
		order.assistant_technician_commission = flt(billed * (assisted_rate / 100.0), 2)
	else:
		order.assistant_technician_commission = 0.0


def ensure_salary_component(component_name=None):
	"""Ensure the HRMS Salary Component for Service Commission exists."""
	component = component_name or get_commission_salary_component()
	if not frappe.db.exists("Salary Component", component):
		comp = frappe.new_doc("Salary Component")
		comp.salary_component = component
		comp.salary_component_abbr = "SC"
		comp.type = "Earning"
		comp.description = _("Commission on billed repairs and services.")
		comp.insert(ignore_permissions=True)


def reverse_payroll_commissions(order_name: str):
	"""Cancel submitted Additional Salary records for an order when delivery is rewound."""
	existing = frappe.get_all(
		"Additional Salary",
		filters={"ref_doctype": "Overhaul Order", "ref_docname": order_name, "docstatus": 1},
		pluck="name",
	)
	for name in existing:
		doc = frappe.get_doc("Additional Salary", name)
		doc.flags.ignore_permissions = True
		doc.cancel()


def record_payroll_commissions(order):
	"""Create or reconcile Additional Salary records in HRMS upon order delivery/completion.

	Idempotent: will not duplicate if matching Additional Salary already exists for this order,
	and cancels stale records if commission amounts or assigned technicians changed.
	"""
	if not is_commission_enabled():
		return

	salary_comp = get_commission_salary_component()
	ensure_salary_component(salary_comp)
	payroll_date = getdate(order.delivered_at) if order.delivered_at else getdate(nowdate())

	desired = {}
	primary_tech = order.get("accepted_technician")
	if primary_tech and flt(order.accepted_technician_commission) > 0:
		desired[primary_tech] = (flt(order.accepted_technician_commission), _("Primary Technician"))
	if order.assistant_technician and flt(order.assistant_technician_commission) > 0:
		desired[order.assistant_technician] = (
			flt(order.assistant_technician_commission),
			_("Assistant Technician"),
		)

	existing_rows = frappe.get_all(
		"Additional Salary",
		filters={
			"salary_component": salary_comp,
			"ref_doctype": "Overhaul Order",
			"ref_docname": order.name,
			"docstatus": 1,
		},
		fields=["name", "employee", "amount"],
	)
	for row in existing_rows:
		expected = desired.get(row.employee)
		if not expected or flt(row.amount) != flt(expected[0]):
			stale = frappe.get_doc("Additional Salary", row.name)
			stale.flags.ignore_permissions = True
			stale.cancel()

	for employee, (amount, role_label) in desired.items():
		_create_additional_salary_if_missing(
			employee=employee,
			amount=amount,
			payroll_date=payroll_date,
			ref_docname=order.name,
			role_label=role_label,
			salary_component=salary_comp,
		)


def _create_additional_salary_if_missing(
	employee, amount, payroll_date, ref_docname, role_label, salary_component=None
):
	"""Safely insert an Additional Salary record if one does not already exist."""
	component = salary_component or get_commission_salary_component()
	existing = frappe.db.get_value(
		"Additional Salary",
		{
			"employee": employee,
			"salary_component": component,
			"ref_doctype": "Overhaul Order",
			"ref_docname": ref_docname,
			"docstatus": ["<", 2],
		},
		"name",
	)
	if existing:
		return

	# Additional Salary needs a Salary Structure Assignment; skip rather than block the order.
	has_structure = frappe.db.get_value(
		"Salary Structure Assignment",
		{
			"employee": employee,
			"docstatus": 1,
			"from_date": ["<=", payroll_date],
		},
		"name",
	)
	if not has_structure:
		frappe.msgprint(
			_("No commission was added to payroll for {0}: they have no Salary Structure Assignment.").format(
				frappe.db.get_value("Employee", employee, "employee_name") or employee
			),
			indicator="orange",
			alert=True,
		)
		return

	doc = frappe.new_doc("Additional Salary")
	doc.employee = employee
	doc.salary_component = component
	doc.amount = flt(amount)
	# Commission is paid on top of the structure, never in place of a structure component.
	doc.overwrite_salary_structure_amount = 0
	doc.payroll_date = payroll_date
	doc.company = get_active_company()
	doc.ref_doctype = "Overhaul Order"
	doc.ref_docname = ref_docname
	doc.description = _("Overhaul Order {0} Service Commission ({1})").format(ref_docname, role_label)
	doc.insert(ignore_permissions=True)
	doc.submit()
