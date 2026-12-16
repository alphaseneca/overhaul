import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint

from overhaul.overhaul.permissions import get_website_customer, is_website_customer

PROTECTED_DEVICE_FIELDS = (
	"customer",
	"has_warranty",
	"warranty_expiry_date",
	"purchase_date",
	"purchase_year",
	"sales_invoice",
	"delivery_note",
	"next_followup_date",
	"last_followup_date",
	"followup_status",
)


class OverhaulCustomerDevice(Document):
	def validate(self):
		if self.reported_issue:
			self.reported_issue = frappe.utils.strip_html(self.reported_issue).strip()

		if self.device_type and not self.device_category:
			from overhaul.overhaul.queries import _get_device_category_ancestry

			anc = _get_device_category_ancestry(self.device_type)
			if anc.get("device_category"):
				self.device_category = anc["device_category"]

		if not is_website_customer() or self.flags.ignore_permissions:
			return

		customer = get_website_customer()
		if not customer:
			frappe.throw(_("Not permitted"), frappe.PermissionError)

		if self.is_new():
			self.customer = customer
			self.has_warranty = 0
			self.warranty_expiry_date = None
			self.purchase_date = None
			self.purchase_year = 0
			self.sales_invoice = None
			self.delivery_note = None
			self.next_followup_date = None
			self.last_followup_date = None
			return

		before = self.get_doc_before_save()
		if not before:
			return
		for field in PROTECTED_DEVICE_FIELDS:
			if field in ("has_warranty", "purchase_year"):
				changed = cint(self.get(field)) != cint(before.get(field))
			else:
				changed = str(self.get(field) or "") != str(before.get(field) or "")
			if changed:
				frappe.throw(
					_("Portal users cannot modify protected warranty or sales fields."),
					frappe.PermissionError,
				)
