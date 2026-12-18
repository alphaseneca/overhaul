"""The 60x40 mm device sticker of an Overhaul Order: values for the HTML format and the label for
Printer Integration's printer command format."""

import frappe
from frappe import _
from frappe.utils import format_date, format_time, get_datetime, getdate

from overhaul.overhaul.company_contact import get_company_contact, make_qr_svg, make_vcard

# 60 x 40 mm label at 203 dpi (8 dots per mm): 480 x 320 dots with 2 mm margins.
# Upper band: a 290-dot lane for company, phones, customer, device and intake, a 2-dot rule with
# 10-dot gutters, and a 136-dot lane for the contact QR code (3-dot cells up to 45 modules).
# Lower band: the order ID barcode and its text, centred across the label.
LABEL_WIDTH = 480
MARGIN = 16
LEFT_WIDTH = 290
DIVIDER_X = 316
RIGHT_X = 328
RIGHT_WIDTH = 136
BAND_BOTTOM = 216
BARCODE_Y = 228
BARCODE_HEIGHT = 48


def device_sticker_context(doc) -> frappe._dict:
	"""Values for the Overhaul Device Sticker HTML format."""
	contact = get_company_contact()
	return frappe._dict(
		company=contact.name,
		phones=contact.phones,
		device=doc.get("device"),
		brand=doc.get("brand"),
		intake=get_intake_label(doc),
		contact_qr_svg=make_qr_svg(make_vcard(contact)),
		contact_caption=_("Technical Support"),
	)


def get_intake_label(doc) -> str:
	"""Intake date, with the time the order was created when it was created that day."""
	if not doc.get("intake_date"):
		return ""
	label = format_date(doc.intake_date)
	if doc.get("creation") and getdate(doc.creation) == getdate(doc.intake_date):
		label += " " + format_time(get_datetime(doc.creation), "HH:mm")
	return label


def device_sticker_label(doc) -> dict:
	"""The device sticker for Printer Integration's `tspl_label`: company, phones, customer, device and
	intake beside the company contact QR code, with the order ID barcode across the bottom."""
	contact = get_company_contact()
	order_id = doc.get("order_id") or doc.name
	device_fonts = ["2", "1"]
	return {
		"width_mm": 60,
		"height_mm": 40,
		"elements": [
			{"type": "bar", "x": DIVIDER_X, "y": MARGIN, "width": 2, "height": BAND_BOTTOM - MARGIN},
			{
				"type": "stack",
				"x": MARGIN,
				"y": MARGIN,
				"width": LEFT_WIDTH,
				"blocks": [
					{"text": contact.name, "fonts": ["3", "2"], "max_lines": 2},
					{"text": " / ".join(contact.phones[:2]), "fonts": ["1"], "gap": 4},
					{"text": doc.get("customer_name"), "fonts": ["3", "2"], "max_lines": 2, "gap": 10},
					{"text": doc.get("device"), "fonts": device_fonts, "group": "device", "gap": 6},
					{"text": doc.get("brand"), "fonts": device_fonts, "group": "device", "gap": 2},
					{"text": get_intake_label(doc), "fonts": ["2", "1"], "gap": 4},
				],
			},
			{
				"type": "qr",
				"x": RIGHT_X,
				"y": MARGIN,
				"width": RIGHT_WIDTH,
				"bottom": BAND_BOTTOM,
				"data": make_vcard(contact),
				"caption": _("Technical Support"),
				"caption_font": "1",
				"caption_y_scale": 2,
				"caption_line_height": 22,
			},
			{
				"type": "code128",
				"x": MARGIN,
				"y": BARCODE_Y,
				"width": LABEL_WIDTH - 2 * MARGIN,
				"height": BARCODE_HEIGHT,
				"value": order_id,
			},
			{
				"type": "text",
				"x": MARGIN,
				"y": BARCODE_Y + BARCODE_HEIGHT + 8,
				"width": LABEL_WIDTH - 2 * MARGIN,
				"align": "center",
				"text": order_id,
				"options": [{"font": "2"}],
			},
		],
	}
