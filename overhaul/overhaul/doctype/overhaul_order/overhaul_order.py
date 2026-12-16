"""Overhaul Order controller and the lookup by Order ID."""

import frappe
from frappe import _
from frappe.contacts.doctype.address.address import get_address_display, get_default_address
from frappe.model.document import Document
from frappe.model.naming import make_autoname
from frappe.utils import add_days, cint, flt, now_datetime

from overhaul.overhaul.assignment import RELEASE_FLAG, sync_technician_assignments
from overhaul.overhaul.batch_intake import (
	BATCH_UNIT_FLAG,
	create_remaining_units,
	format_unit_number,
	take_first_unit,
	unit_order_id,
)
from overhaul.overhaul.commission import calculate_order_commissions, record_payroll_commissions
from overhaul.overhaul.customer_contact import get_customer_contact_details
from overhaul.overhaul.invoicing import is_valid_sales_invoice
from overhaul.overhaul.order_devices import (
	ensure_customer_device,
	sync_customer_device,
	validate_device_selection,
)
from overhaul.overhaul.order_guards import (
	enforce_portal_restrictions,
	guard_identity_fields,
	guard_sales_invoice_edit,
	guard_technician_fields,
	guard_technician_restricted_fields,
	refuse_changes_once_finished,
)
from overhaul.overhaul.order_id import generate_order_id
from overhaul.overhaul.order_states import (
	is_active_work_state,
	is_done_work_state,
	is_not_fixed_state,
	not_fixed_action,
)
from overhaul.overhaul.outcome import NOT_FIXED_FLAG
from overhaul.overhaul.parts import default_warehouse_for_mode, get_item_rate
from overhaul.overhaul.permissions import is_technician_only, is_website_customer
from overhaul.overhaul.pricing import get_device_billing_context
from overhaul.overhaul.technician import get_employee_for_user, validate_employee_is_technician
from overhaul.overhaul.work_log import (
	get_open_work_log_row,
	has_completed_work_log,
	refuse_log_edits,
	sync_total_logged_hours,
	sync_work_log_commissions,
)


class OverhaulOrder(Document):
	def autoname(self):
		# The Order ID is what customers see; the document name stays internal.
		self.name = make_autoname("OH-.YYYY.-.#####", doc=self)

	def before_insert(self):
		self._clear_caller_identity()
		self.not_fixed_reason = None
		if not self.is_batch and self.batch_units:
			self.set("batch_units", [])
		if self.is_batch:
			take_first_unit(self)
		self.front_desk_charge = frappe.db.get_single_value("Overhaul Settings", "front_desk_charge") or 0
		self.batch_order_id = self.batch_order_id or generate_order_id()
		self._sync_batch_and_order_id()

	def validate(self):
		refuse_changes_once_finished(self)
		refuse_log_edits(self)
		guard_identity_fields(self)
		guard_sales_invoice_edit(self)
		if not self.is_batch and self.batch_units:
			self.set("batch_units", [])

		if self.workflow_state:
			self.status = self.workflow_state

		guard_technician_restricted_fields(self)
		guard_technician_fields(self)
		self._guard_not_fixed_reason()
		enforce_portal_restrictions(self)
		self._sync_batch_and_order_id()
		if self.customer_device:
			sync_customer_device(self)
		self._validate_intake_selection()
		if self.is_new() or not is_technician_only():
			self._auto_service_charge()
		self._sync_device_description()
		self._sync_part_names()
		self._sync_part_warehouses()
		self._sync_part_rates()
		self._sync_customer_address()
		self._sync_customer_contact()
		self._validate_fulfillment_and_addresses()
		self._handle_workflow_transition()
		self._sync_technician_names()
		self._validate_technicians()
		self._calculate_totals()
		calculate_order_commissions(self)
		sync_total_logged_hours(self)
		sync_work_log_commissions(self)

		if self.service_mode == "On-Site":
			self.pickup_from_customer = 0
			self.delivery_to_customer = 0
			self.pickup_scheduled_at = None

		if not self.customer_device:
			ensure_customer_device(self)

	def _clear_caller_identity(self):
		"""The order ID is printed and scanned, so only the server sets it (batch units excepted)."""
		if self.flags.get(BATCH_UNIT_FLAG):
			return
		self.batch_order_id = self.order_id = self.unit_number = None
		self.total_units = 1

	def _sync_batch_and_order_id(self):
		self.batch_order_id = self.batch_order_id or self.name
		self.unit_number = format_unit_number(self.unit_number)
		self.total_units = max(cint(self.total_units), 1)
		self.order_id = unit_order_id(self.batch_order_id, self.unit_number, self.total_units)

	def _sync_technician_names(self):
		# Stored on the order so technicians see names without reading Employee records.
		def name_of(employee):
			return frappe.db.get_value("Employee", employee, "employee_name") if employee else None

		self.accepted_technician_name = name_of(self.accepted_technician)
		self.assistant_technician_name = name_of(self.assistant_technician)
		for row in [*(self.work_logs or []), *(self.release_logs or [])]:
			row.employee_name = name_of(row.employee)

	def _sync_part_names(self):
		# Filled here rather than by fetch_from: technicians add parts but cannot read Item.
		for row in self.items or []:
			if row.item_code:
				row.item_name = frappe.db.get_value("Item", row.item_code, "item_name")

	def _calculate_totals(self):
		self.parts_total = sum(flt(row.qty) * flt(row.rate) for row in self.items or [] if row.item_code)
		self.total_amount = flt(self.front_desk_charge) + flt(self.service_charge) + flt(self.parts_total)

	def _handle_workflow_transition(self):
		"""Guards and side effects of workflow actions."""
		if self.is_new() or not self.has_value_changed("workflow_state"):
			return

		before = self.get_doc_before_save()
		previous = before.workflow_state if before else None

		if is_active_work_state(self.workflow_state) and not is_active_work_state(previous):
			if not self.accepted_technician or is_technician_only():
				employee = get_employee_for_user()
				if not employee:
					frappe.throw(_("Link your user to an Employee record to accept orders."))
				self.accepted_technician = employee
				self.accepted_at = self.accepted_at or now_datetime()
			validate_employee_is_technician(self.accepted_technician, self.service_mode)

		if is_done_work_state(self.workflow_state) and is_active_work_state(previous):
			if get_open_work_log_row(self):
				frappe.throw(_("Use End Work before completing the order."))
			if not has_completed_work_log(self):
				frappe.throw(_("Use Start Work and End Work at least once before completing the order."))

		if is_not_fixed_state(self.workflow_state):
			self._mark_not_fixed()

		if self.workflow_state == "Open" and is_active_work_state(previous):
			if not self.flags.get(RELEASE_FLAG):
				frappe.throw(_("Use Release so that the reason is recorded."))
			self.accepted_technician = None
			self.accepted_at = None
			self.assistant_technician = None

		post_bill_states = ("Waiting For Delivery", "Sent for Delivery", "Delivered", "Closed")
		if self.workflow_state in post_bill_states and previous not in post_bill_states:
			if not is_valid_sales_invoice(self):
				frappe.throw(
					_("Submit a Sales Invoice for customer {0} before delivery or closing the order.").format(
						self.customer
					)
				)

		if self.workflow_state in ("Delivered", "Closed") and previous not in ("Delivered", "Closed"):
			if not self.delivered_at:
				self.delivered_at = now_datetime()
			if not self.followup_date:
				days = frappe.db.get_single_value("Overhaul Settings", "followup_days") or 7
				self.followup_date = add_days(self.delivered_at, days)

	def _guard_not_fixed_reason(self):
		"""The reason is written once, by Mark Unrepairable or Mark Unserviceable."""
		if self.is_new() or self.flags.get(NOT_FIXED_FLAG):
			return
		if self.has_value_changed("not_fixed_reason"):
			frappe.throw(
				_("Use {0} so the reason is recorded.").format(_(not_fixed_action(self.order_type))),
				frappe.PermissionError,
			)

	def _mark_not_fixed(self):
		"""The device goes back unrepaired: no service charge, so no commission; parts stay billed."""
		if not self.not_fixed_reason:
			frappe.throw(_("Use {0} so the reason is recorded.").format(_(not_fixed_action(self.order_type))))
		if get_open_work_log_row(self):
			frappe.throw(_("Use End Work first."))
		self.service_charge = 0

	def _validate_technicians(self):
		if self.accepted_technician and (self.is_new() or self.has_value_changed("accepted_technician")):
			validate_employee_is_technician(self.accepted_technician, self.service_mode)
		if not self.assistant_technician:
			return
		if self.assistant_technician == self.accepted_technician:
			frappe.throw(_("The assistant technician cannot also be the primary technician."))
		validate_employee_is_technician(self.assistant_technician, self.service_mode)

	def after_insert(self):
		if self.flags.batch_units:
			create_remaining_units(self)

	def on_update(self):
		sync_technician_assignments(self)
		trigger_state = (
			frappe.db.get_single_value("Overhaul Settings", "commission_trigger_state") or "Delivered"
		)
		if trigger_state == "Closed" and self.workflow_state == "Closed":
			record_payroll_commissions(self)
		elif trigger_state == "Delivered" and self.workflow_state in ("Delivered", "Closed"):
			record_payroll_commissions(self)

	def _sync_part_warehouses(self):
		"""Warehouse comes from Overhaul Settings by service mode and is recorded on the row."""
		default = default_warehouse_for_mode(self.service_mode)
		if not default:
			return
		for row in self.items or []:
			if not row.warehouse:
				row.warehouse = default

	def _sync_part_rates(self):
		"""Fill blank part rates from the catalogue. Set rates stay frozen."""
		for row in self.items or []:
			if row.item_code and not row.rate:
				row.rate = get_item_rate(row.item_code)
				if not row.rate:
					frappe.msgprint(
						_("{0} has no rate in the parts price list").format(row.item_code),
						indicator="orange",
						alert=True,
					)

	def _sync_customer_address(self):
		"""The address must belong to the customer; default to the customer's address."""
		if not self.customer:
			self.customer_address = self.address_display = None
			return

		if self.customer_address:
			owned = frappe.db.exists(
				"Dynamic Link",
				{
					"parenttype": "Address",
					"parent": self.customer_address,
					"link_doctype": "Customer",
					"link_name": self.customer,
				},
			)
			if not owned:
				frappe.throw(
					_("Address {0} does not belong to customer {1}").format(
						self.customer_address, self.customer
					)
				)
			self.address_display = get_address_display(self.customer_address)
			return

		self.customer_address = get_default_address("Customer", self.customer)
		self.address_display = get_address_display(self.customer_address) if self.customer_address else None

	def _sync_customer_contact(self):
		# Read at every save, so each stage's SMS and email use the current details.
		details = get_customer_contact_details(self.customer)
		self.customer_mobile = details.get("mobile_no")
		self.customer_email = details.get("email_id")

	def _validate_intake_selection(self):
		if not self.device_type:
			frappe.throw(_("Device is required"))
		validate_device_selection(self)

	def _auto_service_charge(self):
		if self.not_fixed_reason:
			return
		charge_fields = ("device_type", "order_type")
		if is_website_customer():
			ctx = get_device_billing_context(self)
			self.service_charge = ctx.get("default_service_charge") or 0
			return
		if self.is_new() or any(self.has_value_changed(f) for f in charge_fields) or not self.service_charge:
			ctx = get_device_billing_context(self)
			if ctx.get("default_service_charge") and not self.service_charge:
				self.service_charge = ctx["default_service_charge"]

	def _sync_device_description(self):
		if self.device_type and not self.device_description:
			self.device_description = self.device_type

	def _validate_fulfillment_and_addresses(self):
		if self.service_mode == "On-Site":
			if not self.customer_address:
				frappe.throw(_("Address is required for On-Site orders"))
			return

		if (self.pickup_from_customer or self.delivery_to_customer) and not self.customer_address:
			frappe.throw(_("No address is selected. Customer Address is required for Pickup or Delivery."))

		if self.is_batch and self.batch_units:
			for row in self.batch_units:
				if row.customer_device:
					dev_customer = frappe.db.get_value(
						"Overhaul Customer Device", row.customer_device, "customer"
					)
					if dev_customer and self.customer and dev_customer != self.customer:
						frappe.throw(
							_("Registered device {0} in row #{1} does not belong to {2}.").format(
								row.customer_device, row.idx, self.customer
							)
						)


@frappe.whitelist(methods=["GET", "POST"])
def get_order_by_id(order_id: str) -> dict:
	"""Find an order by its Order ID, or the first unit of a batch by the Batch Order ID."""
	code = (order_id or "").strip()
	if not code:
		frappe.throw(_("Enter an Order ID."))

	fields = [
		"name",
		"order_id",
		"batch_order_id",
		"unit_number",
		"total_units",
		"customer_name",
		"workflow_state",
		"service_mode",
	]
	if 2 in frappe.get_meta("Overhaul Order").get_permlevel_access("read"):
		fields.append("accepted_technician")

	for field in ("order_id", "batch_order_id"):
		orders = frappe.get_list(
			"Overhaul Order",
			filters={field: code},
			fields=fields,
			order_by="creation asc",
			limit=1,
		)
		if orders:
			return orders[0]
	frappe.throw(_("No order found for {0}").format(code), frappe.DoesNotExistError)
