import frappe
from frappe import _

from overhaul.overhaul.portal import list_devices, require_customer

no_cache = 1


def get_context(context):
	if frappe.session.user == "Guest":
		frappe.local.flags.redirect_location = "/login?redirect-to=/my-devices"
		raise frappe.Redirect
	context.show_sidebar = True
	context.title = _("My Devices")
	context.devices = list_devices(require_customer())
