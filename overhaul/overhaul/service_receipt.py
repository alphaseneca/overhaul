"""The 80 mm service receipt of an Overhaul Order, as blocks for Printer Integration's printer command format."""

import frappe
from frappe import _
from frappe.utils import flt


def service_receipt_blocks(doc) -> list[dict]:
	"""Receipt blocks for Printer Integration's `escpos_receipt`."""
	company = frappe.db.get_single_value("Global Defaults", "default_company") or ""
	phone = frappe.db.get_value("Company", company, "phone_no") if company else ""
	order_id = doc.get("order_id") or doc.name

	blocks = [
		{"type": "heading", "text": company or _("Service Receipt")},
		{"type": "text", "text": phone, "align": "center"},
		{"type": "text", "text": _("Service Receipt"), "align": "center", "bold": True},
		{"type": "barcode", "value": order_id},
		{"type": "rule"},
		{"type": "pair", "left": _("Order ID:"), "right": order_id},
		{"type": "pair", "left": _("Intake Date:"), "right": doc.get_formatted("intake_date")},
		{"type": "pair", "left": _("Customer:"), "right": doc.get("customer_name")},
	]
	order_type = " - ".join(part for part in (doc.get("order_type"), doc.get("service_mode")) if part)
	if order_type:
		blocks.append({"type": "pair", "left": _("Order Type:"), "right": order_type})

	blocks += [
		{"type": "rule"},
		{"type": "text", "text": _("Device"), "bold": True},
		{"type": "pair", "left": _("Device:"), "right": doc.get("device")},
	]
	for label, fieldname in ((_("Brand:"), "brand"), (_("Model:"), "model"), (_("Serial No:"), "serial_no")):
		if doc.get(fieldname):
			blocks.append({"type": "pair", "left": label, "right": doc.get(fieldname)})

	if doc.get("issue_description"):
		blocks += [
			{"type": "rule"},
			{"type": "text", "text": _("Reported Issue"), "bold": True},
			{"type": "text", "text": doc.issue_description},
		]

	if flt(doc.get("front_desk_charge")):
		currency = frappe.db.get_default("currency") or ""
		amount = f"{currency} {flt(doc.front_desk_charge):,.2f}".strip()
		blocks += [
			{"type": "rule"},
			{"type": "pair", "left": _("Front Desk Charge"), "right": amount, "bold": True},
		]

	blocks += [
		{"type": "rule"},
		{
			"type": "text",
			"text": _("Please keep this receipt and bring it when you collect your device."),
			"align": "center",
		},
	]
	return blocks
