"""Overhaul Work Log session management."""

import frappe
from frappe import _
from frappe.utils import flt, get_datetime, now_datetime, time_diff_in_seconds

from overhaul.overhaul.order_states import is_active_work_state
from overhaul.overhaul.technician import get_employee_for_user

LOGS_FLAG = "overhaul_logs_written_by_server"
# Fields of the log tables that only the work-session and release endpoints may set.
LOG_FIELDS = {
	"work_logs": (
		"employee",
		"started_at",
		"ended_at",
		"duration_minutes",
		"work_description",
	),
	"release_logs": ("employee", "release_reason", "release_notes", "released_at"),
}


def refuse_log_edits(order):
	"""Work and release logs are a record: a form or REST save may not add, change or remove rows."""
	if order.flags.get(LOGS_FLAG):
		return
	before = order.get_doc_before_save()
	for table, fields in LOG_FIELDS.items():
		if _log_rows(order, table, fields) != (_log_rows(before, table, fields) if before else []):
			frappe.throw(
				_("{0} are recorded by the order's actions and cannot be edited.").format(
					_(order.meta.get_label(table))
				),
				frappe.PermissionError,
			)


def _log_rows(order, table, fields):
	meta = frappe.get_meta(order.meta.get_options(table))
	return [tuple(_comparable(meta, field, row.get(field)) for field in fields) for row in order.get(table)]


def _comparable(meta, field, value):
	if not value:
		return None
	if meta.get_field(field).fieldtype == "Datetime":
		return get_datetime(value)
	return str(value)


def _check_session_owner(order):
	"""Only the assigned primary or assistant technician, or a manager, may log time on an order."""
	current_employee = get_employee_for_user()
	if (
		"Maintenance Manager" in frappe.get_roles()
		or order.accepted_technician == current_employee
		or (order.assistant_technician and order.assistant_technician == current_employee)
	):
		return
	frappe.throw(_("Only the assigned technician can log work on this order"), frappe.PermissionError)


def _commission_rate_for_employee(employee, is_assistant=False):
	from overhaul.overhaul.commission import get_commission_rates_for_employee

	rates = get_commission_rates_for_employee(employee)
	return rates[1] if is_assistant else rates[0]


def get_open_work_log_row(order, employee=None):
	if employee:
		for row in order.work_logs:
			if row.employee == employee and not row.ended_at:
				return row
		return None
	for row in order.work_logs:
		if not row.ended_at:
			return row
	return None


def has_completed_work_log(order, employee=None):
	if employee:
		return any(row.employee == employee and row.ended_at for row in order.work_logs)
	return any(row.ended_at for row in order.work_logs)


def sync_total_logged_hours(order):
	total_minutes = 0
	for row in order.work_logs or []:
		if row.ended_at and row.started_at:
			seconds = time_diff_in_seconds(row.ended_at, row.started_at)
			row.duration_minutes = max(int(seconds / 60), 1)
			total_minutes += row.duration_minutes
		else:
			row.duration_minutes = 0
	order.total_logged_hours = flt(total_minutes / 60, 2)


def sync_work_log_commissions(order):
	"""Compute permlevel-1 work-log commission fields server-side so callers cannot forge them."""
	from overhaul.overhaul.commission import commission_base, is_commission_enabled

	if not is_commission_enabled():
		for row in order.work_logs or []:
			row.commission_rate = 0
			row.commission_amount = 0
		return

	billed = commission_base(order)
	for row in order.work_logs or []:
		if not row.employee:
			continue
		is_assistant = bool(order.assistant_technician and row.employee == order.assistant_technician)
		if not row.commission_rate:
			row.commission_rate = _commission_rate_for_employee(row.employee, is_assistant=is_assistant)
		if row.ended_at and billed and row.commission_rate:
			row.commission_amount = billed * (row.commission_rate / 100)


def end_work_log_session(order, open_row, work_description=None):
	open_row.ended_at = now_datetime()
	seconds = time_diff_in_seconds(open_row.ended_at, open_row.started_at)
	open_row.duration_minutes = max(int(seconds / 60), 1)
	if work_description:
		open_row.work_description = work_description
	sync_total_logged_hours(order)
	sync_work_log_commissions(order)


@frappe.whitelist(methods=["GET", "POST"])
def get_work_log_status(overhaul_order: str) -> dict:
	frappe.has_permission("Overhaul Order", "read", doc=overhaul_order, throw=True)
	order = frappe.get_doc("Overhaul Order", overhaul_order)
	current_emp = get_employee_for_user()
	open_row = (
		get_open_work_log_row(order, current_emp)
		if current_emp in (order.accepted_technician, order.assistant_technician)
		else get_open_work_log_row(order)
	)
	return {
		"has_open_session": bool(open_row),
		"started_at": open_row.started_at if open_row else None,
		"completed_sessions": sum(1 for row in order.work_logs if row.ended_at),
		"can_mark_repaired": bool(not get_open_work_log_row(order) and has_completed_work_log(order)),
	}


@frappe.whitelist(methods=["POST"])
def start_work_log(overhaul_order: str) -> dict:
	frappe.has_permission("Overhaul Order", "write", doc=overhaul_order, throw=True)
	order = frappe.get_doc("Overhaul Order", overhaul_order)
	_check_session_owner(order)
	if not is_active_work_state(order.workflow_state):
		frappe.throw(_("Work can be logged only while the order is In Repair or In Servicing."))

	current_emp = get_employee_for_user()
	employee = (
		current_emp
		if current_emp in (order.accepted_technician, order.assistant_technician)
		else order.accepted_technician
	)
	if not employee:
		frappe.throw(_("Accept the order before logging work."))

	if get_open_work_log_row(order, employee):
		frappe.throw(_("Work is already started. Use End Work first."))

	is_assistant = bool(order.assistant_technician and employee == order.assistant_technician)
	order.append(
		"work_logs",
		{
			"employee": employee,
			"started_at": now_datetime(),
			"commission_rate": _commission_rate_for_employee(employee, is_assistant=is_assistant),
		},
	)
	order.flags[LOGS_FLAG] = True
	order.save(ignore_permissions=True)
	return get_work_log_status(overhaul_order)


@frappe.whitelist(methods=["POST"])
def end_work_log(overhaul_order: str, work_description: str | None = None) -> dict:
	frappe.has_permission("Overhaul Order", "write", doc=overhaul_order, throw=True)
	order = frappe.get_doc("Overhaul Order", overhaul_order)
	_check_session_owner(order)
	current_emp = get_employee_for_user()
	open_row = (
		get_open_work_log_row(order, current_emp)
		if current_emp in (order.accepted_technician, order.assistant_technician)
		else get_open_work_log_row(order)
	)
	if not open_row:
		frappe.throw(_("Work has not been started. Use Start Work first."))

	end_work_log_session(order, open_row, work_description=work_description)
	order.flags[LOGS_FLAG] = True
	order.save(ignore_permissions=True)
	return get_work_log_status(overhaul_order)
