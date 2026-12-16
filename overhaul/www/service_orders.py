import frappe
from frappe import _

from overhaul.overhaul.portal import get_order, list_orders, require_customer

no_cache = 1


def get_context(context):
	if frappe.session.user == "Guest":
		frappe.local.flags.redirect_location = "/login?redirect-to=/service-orders"
		raise frappe.Redirect
	customer = require_customer()
	context.show_sidebar = True
	name = frappe.form_dict.get("order")
	if name:
		context.order = get_order(customer, name)
		context.title = _("Service Order {0}").format(context.order.order_id)
	else:
		context.orders = list_orders(customer)
		context.title = _("Service Orders")
