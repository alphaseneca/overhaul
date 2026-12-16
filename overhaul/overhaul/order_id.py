"""Order IDs given to customers, e.g. OH2611220001."""

import frappe
from frappe.model.naming import make_autoname

DEFAULT_PREFIX = "OH"


def generate_order_id() -> str:
	"""Daily sequence from a standard naming series; the series row lock prevents duplicates."""
	prefix = frappe.db.get_single_value("Overhaul Settings", "order_id_prefix") or DEFAULT_PREFIX
	return make_autoname(f"{prefix}.YY.MM.DD.####")
