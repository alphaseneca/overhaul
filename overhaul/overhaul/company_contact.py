"""The default company's contact card (vCard 3.0), printed as a QR code on stickers."""

import re
from io import BytesIO

import frappe
from frappe.contacts.doctype.address.address import get_default_address


def get_company_contact() -> frappe._dict:
	"""Name and phone numbers of the default company (Global Defaults): the Company's Phone No.
	and the Phone of its default Address."""
	company = frappe.db.get_single_value("Global Defaults", "default_company")
	if not company:
		return frappe._dict(phones=[])

	name, phone = frappe.db.get_value("Company", company, ["company_name", "phone_no"]) or (None, None)
	address = get_default_address("Company", company)
	landline = frappe.db.get_value("Address", address, "phone") if address else None
	phones = [p for p in (phone, landline) if p]
	return frappe._dict(name=name or company, phones=list(dict.fromkeys(phones)))


def make_vcard(contact: frappe._dict) -> str:
	"""Build a vCard 3.0 (RFC 2426) with the name and phone numbers only, so the QR code stays small
	enough to print with large cells that a phone camera reads at a glance."""
	lines = ["BEGIN:VCARD", "VERSION:3.0", f"N:{_escape(contact.name)};;;;", f"FN:{_escape(contact.name)}"]
	lines.extend(f"TEL:{_escape(phone)}" for phone in contact.phones)
	lines.append("END:VCARD")
	return "\r\n".join(lines)


def make_qr_svg(data: str) -> str:
	"""Render data as an SVG QR code sized by CSS (viewBox only, no fixed width/height)."""
	from pyqrcode import create

	stream = BytesIO()
	create(data, error="M", encoding="utf-8").svg(stream, scale=1, quiet_zone=1, xmldecl=False, omithw=True)
	return stream.getvalue().decode()


def _escape(value) -> str:
	text = re.sub(r"[\x00-\x1f\x7f]+", " ", str(value or "")).strip()
	return text.replace("\\", "\\\\").replace(",", "\\,").replace(";", "\\;")
