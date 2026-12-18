"""Mark an order Unrepairable or Unserviceable.

The workflow action needs a reason first, so, like Release, it has its own entry
point. The reason is a choice from the Not Fixed Reason field (the business edits
its options in Customize Form); the explanation goes in Resolution Notes. The order then goes to billing as usual: the front desk charge and the
parts already used are billed, the repair or service is not.
"""

import frappe
from frappe import _
from frappe.model.workflow import apply_workflow
from frappe.utils import strip_html

from overhaul.overhaul.order_states import not_fixed_action
from overhaul.overhaul.work_log import LOGS_FLAG, end_work_log_session

NOT_FIXED_FLAG = "overhaul_not_fixed_in_progress"


@frappe.whitelist(methods=["POST"])
def mark_not_fixed(overhaul_order: str, not_fixed_reason: str, resolution_notes: str | None = None) -> str:
	if not_fixed_reason not in not_fixed_reasons():
		frappe.throw(_("Choose a reason."))
	if not_fixed_reason == "Other" and not strip_html(resolution_notes or "").strip():
		frappe.throw(_("Add resolution notes when the reason is Other."))

	frappe.has_permission("Overhaul Order", "write", doc=overhaul_order, throw=True)
	order = frappe.get_doc("Overhaul Order", overhaul_order)
	action = not_fixed_action(order.order_type)

	for row in list(order.work_logs or []):
		if not row.ended_at:
			end_work_log_session(
				order,
				row,
				work_description=_("Closed when the order was marked {0}").format(
					_(action.removeprefix("Mark "))
				),
			)

	order.not_fixed_reason = not_fixed_reason
	if resolution_notes is not None:
		order.resolution_notes = resolution_notes
	order.flags[NOT_FIXED_FLAG] = True
	order.flags[LOGS_FLAG] = True
	order.save()
	return apply_workflow(order, action).name


def not_fixed_reasons() -> list[str]:
	"""The field's options, so a business's Customize Form changes apply."""
	options = frappe.get_meta("Overhaul Order").get_options("not_fixed_reason")
	return [option for option in options.split("\n") if option]
