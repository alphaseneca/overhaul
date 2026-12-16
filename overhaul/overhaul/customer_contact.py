"""The customer's mobile number and email, read from their primary Contact."""

import frappe
from frappe.contacts.doctype.contact.contact import get_default_contact


def get_customer_contact_details(customer: str | None) -> frappe._dict:
	"""Mobile No and Email Id (the primary ones) of the customer's primary Contact.

	The Customer's own Mobile No and Email Id are copies that ERPNext refreshes only
	when the Customer is saved, so a number changed on the Contact never reaches
	them. Without a Customer Primary Contact, Frappe's default contact is used: the
	linked contact marked Is Primary Contact, else the first linked one.
	"""
	if not customer:
		return frappe._dict()
	contact = frappe.db.get_value("Customer", customer, "customer_primary_contact") or get_default_contact(
		"Customer", customer
	)
	if not contact:
		return frappe._dict()
	return frappe.db.get_value("Contact", contact, ["mobile_no", "email_id"], as_dict=True) or frappe._dict()
