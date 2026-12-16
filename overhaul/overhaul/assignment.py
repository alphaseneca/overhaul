"""Who works on an order: release with a recorded reason, and Frappe assignments.

Accepting and completing are native workflow actions handled by the Overhaul
Order controller. Release needs a reason first, so it has its own entry point;
the technician or a Maintenance Manager releases. The order's technicians are
assigned to it with Frappe's Assign To, so it is in their to-do list and
notifications can reach them through its assignees. Commission follows the
technicians, so their to-dos end only with Release or the end of the order.
"""

from functools import partial

import frappe
from frappe import _
from frappe.desk.form.assign_to import add as assign_to_add
from frappe.desk.form.assign_to import set_status
from frappe.model.workflow import apply_workflow
from frappe.utils import now_datetime

from overhaul.overhaul.order_states import is_active_work_state
from overhaul.overhaul.work_log import LOGS_FLAG, end_work_log_session, get_open_work_log_row

RELEASE_FLAG = "overhaul_release_in_progress"
TECHNICIAN_FIELDS = ("accepted_technician", "assistant_technician")
FINAL_STATES = ("Closed", "Cancelled")


@frappe.whitelist(methods=["POST"])
def release_order(overhaul_order: str, release_reason: str, release_notes: str | None = None) -> str:
	if not release_reason:
		frappe.throw(_("Release reason is required"))
	if release_reason == "Other" and not release_notes:
		frappe.throw(_("Add notes when the reason is Other."))

	frappe.has_permission("Overhaul Order", "write", doc=overhaul_order, throw=True)

	order = frappe.get_doc("Overhaul Order", overhaul_order)
	if not is_active_work_state(order.workflow_state):
		frappe.throw(_("Only orders In Repair or In Servicing can be released."))

	for open_row in list(order.work_logs or []):
		if not open_row.ended_at:
			end_work_log_session(order, open_row, work_description=_("Closed when the order was released"))

	order.append(
		"release_logs",
		{
			"employee": order.accepted_technician,
			"released_by": frappe.session.user,
			"release_reason": release_reason,
			"release_notes": release_notes,
			"released_at": now_datetime(),
		},
	)
	# The Release transition clears the claim; the technician keeps access until then.
	order.flags[RELEASE_FLAG] = True
	order.flags[LOGS_FLAG] = True
	order.save()
	return apply_workflow(order, "Release").name


def sync_technician_assignments(order) -> None:
	"""Assign the order to its technicians; end the assignment when they leave it or it ends."""
	before = order.get_doc_before_save()
	if order.workflow_state in FINAL_STATES:
		if before and before.workflow_state not in FINAL_STATES:
			# After commit, so the Cancelled notification still finds its assignees.
			users = [_user_of(order.get(field)) for field in TECHNICIAN_FIELDS]
			frappe.db.after_commit.add(partial(_end_assignments, order.doctype, order.name, users, "Closed"))
		return

	for field in TECHNICIAN_FIELDS:
		previous, current = (before.get(field) if before else None), order.get(field)
		if previous == current:
			continue
		_end_assignments(order.doctype, order.name, [_user_of(previous)], "Cancelled")
		user = _user_of(current)
		if user and not _open_todo(order.doctype, order.name, user):
			assign_to_add({"assign_to": [user], "doctype": order.doctype, "name": order.name})


def _end_assignments(doctype, name, users, status):
	for user in users:
		if user and (todo := _open_todo(doctype, name, user)):
			set_status(doctype, name, todo=todo, status=status, ignore_permissions=True)


def _open_todo(doctype, name, user):
	return frappe.db.get_value(
		"ToDo", {"reference_type": doctype, "reference_name": name, "allocated_to": user, "status": "Open"}
	)


def _user_of(employee):
	return frappe.db.get_value("Employee", employee, "user_id") if employee else None


def keep_technician_todo(todo, method=None):
	"""Refuse to end a technician's to-do for an order on its own.

	Removing the assignment in the sidebar, closing the to-do, giving it to someone
	else or deleting it would hide the order from its technician with no record.
	"""
	if todo.reference_type != "Overhaul Order" or not todo.reference_name:
		return
	before = todo if method == "on_trash" else todo.get_doc_before_save()
	if not before or before.status != "Open":
		return
	unchanged = (
		method != "on_trash"
		and todo.status == "Open"
		and todo.allocated_to == before.allocated_to
		and todo.reference_type == before.reference_type
		and todo.reference_name == before.reference_name
	)
	if unchanged or not _is_order_technician(before.reference_name, before.allocated_to):
		return
	frappe.throw(
		_("{0} is a technician on this order. Use Release to take them off the order.").format(
			before.allocated_to
		),
		frappe.PermissionError,
	)


def _is_order_technician(order_name, user):
	order = frappe.db.get_value(
		"Overhaul Order", order_name, ["workflow_state", *TECHNICIAN_FIELDS], as_dict=True
	)
	if not order or order.workflow_state in FINAL_STATES:
		return False
	return user in {_user_of(order.get(field)) for field in TECHNICIAN_FIELDS}
