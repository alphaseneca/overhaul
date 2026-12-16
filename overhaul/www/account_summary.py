import frappe
from frappe import _

from overhaul.overhaul.portal import account_summary, require_customer

no_cache = 1


def get_context(context):
	if frappe.session.user == "Guest":
		frappe.local.flags.redirect_location = "/login?redirect-to=/account-summary"
		raise frappe.Redirect
	context.show_sidebar = True
	context.title = _("Account Summary")
	context.summary = account_summary(require_customer())
