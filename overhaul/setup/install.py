"""Install and migrate hooks. Everything here is idempotent."""

import frappe
from frappe.email.doctype.notification.notification import create_notifications, get_notification_templates

from overhaul.overhaul.technician import ensure_technician_groups
from overhaul.setup.custom_fields import ensure_custom_fields
from overhaul.setup.portal import ensure_portal_web_form
from overhaul.setup.workflow import ensure_workflow


def after_install():
	after_migrate()


def after_migrate():
	ensure_technician_groups()
	ensure_custom_fields()
	ensure_workflow()
	ensure_portal_web_form()
	ensure_settings()
	ensure_notifications()
	frappe.clear_cache()


def ensure_notifications():
	"""Create the shipped notifications once; after that they belong to the site and are edited there."""
	create_notifications(get_notification_templates(notification_templates_path()), update=False)


def notification_templates_path():
	return frappe.get_app_path("overhaul", "setup", "notification_templates")


def ensure_settings():
	settings = frappe.get_single("Overhaul Settings")
	if not settings.parts_price_list:
		settings.parts_price_list = _ensure_parts_price_list()
	settings.save(ignore_permissions=True)


PARTS_PRICE_LIST = "Overhaul Parts"


def _ensure_parts_price_list():
	if frappe.db.exists("Price List", PARTS_PRICE_LIST):
		_keep_retail_default()
		return PARTS_PRICE_LIST
	currency = frappe.db.get_default("currency")
	if not currency:
		# Created on the first migrate after the setup wizard has set a currency.
		return None
	frappe.get_doc(
		{
			"doctype": "Price List",
			"price_list_name": PARTS_PRICE_LIST,
			"selling": 1,
			"buying": 0,
			"currency": currency,
		}
	).insert(ignore_permissions=True)
	_keep_retail_default()
	return PARTS_PRICE_LIST


def _keep_retail_default():
	"""ERPNext makes the first selling price list the store default; the parts list must never be it."""
	if frappe.db.get_single_value("Selling Settings", "selling_price_list") != PARTS_PRICE_LIST:
		return
	retail = frappe.db.get_value("Price List", {"selling": 1, "enabled": 1, "name": ("!=", PARTS_PRICE_LIST)})
	frappe.db.set_single_value("Selling Settings", "selling_price_list", retail)
