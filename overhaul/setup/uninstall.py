"""Remove what Overhaul wrote onto standard records.

Custom fields, notifications, print formats and the workspace carry the
Overhaul module, so Frappe deletes them itself when the app is removed. The
parts price list and commission component are kept when documents still refer
to them, the technician Employee Groups when they still have members.
"""

import frappe

from overhaul.overhaul.commission import DEFAULT_SALARY_COMPONENT
from overhaul.overhaul.technician import IN_HOUSE_GROUP, ON_SITE_GROUP
from overhaul.setup.install import PARTS_PRICE_LIST
from overhaul.setup.portal import remove_portal_web_form
from overhaul.setup.workflow import remove_workflow


def before_uninstall():
	# Frappe's uninstall leaves scheduled jobs until the next sync.
	frappe.db.delete("Scheduled Job Type", {"method": ("like", "overhaul.%")})
	remove_portal_web_form()
	remove_workflow()
	# Overhaul Settings is dropped with the app; its links must not keep these alive.
	frappe.db.delete("Singles", {"doctype": "Overhaul Settings"})
	_delete_if_unused("Price List", PARTS_PRICE_LIST)
	_delete_if_unused("Salary Component", DEFAULT_SALARY_COMPONENT)
	for group in (IN_HOUSE_GROUP, ON_SITE_GROUP):
		if not frappe.db.exists("Employee Group Table", {"parent": group}):
			_delete_if_unused("Employee Group", group)
	frappe.clear_cache()


def _delete_if_unused(doctype, name):
	"""Masters created on install go too, unless transactions still refer to them."""
	if not frappe.db.exists("DocType", doctype):
		return
	try:
		frappe.delete_doc(doctype, name, ignore_permissions=True, ignore_missing=True)
	except frappe.LinkExistsError:
		# Kept on purpose; the uninstall shouldn't report it as a failure.
		frappe.clear_last_message()
