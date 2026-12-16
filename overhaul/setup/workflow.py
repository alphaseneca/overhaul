"""The Overhaul Order workflow, kept in code and re-asserted on every migrate."""

import frappe

from overhaul.overhaul.order_states import WORKFLOW_ACTIONS, WORKFLOW_STATES

WORKFLOW_NAME = "Overhaul Order"

# Roles that submit Delivery Notes. Their submission advances the order.
DISPATCH_ROLES = ("Maintenance Manager", "Stock User", "Delivery User")

# The technician releases their own order; a manager takes a technician off one.
RELEASE_ROLES = ("Maintenance User", "Maintenance Manager", "System Manager")

# Only billed orders marked Delivery to Customer enter the delivery states;
# the others go from Ready to Bill to Closed when the customer collects the device.
DELIVERY_CONDITION = "doc.sales_invoice and doc.delivery_to_customer"


def _transition(state, action, next_state, allowed, condition=None):
	row = {"state": state, "action": action, "next_state": next_state, "allowed": allowed}
	if condition:
		row["condition"] = condition
	return row


TRANSITIONS = [
	_transition("Draft", "Submit to Queue", "Open", "Sales User"),
	_transition("Draft", "Submit to Queue", "Open", "Maintenance Manager"),
	_transition("Open", "Accept Order", "In Repair", "Maintenance User", "doc.order_type == 'Repair'"),
	_transition("Open", "Accept Order", "In Servicing", "Maintenance User", "doc.order_type == 'Service'"),
	*[
		_transition(state, "Release", "Open", role)
		for state in ("In Repair", "In Servicing")
		for role in RELEASE_ROLES
	],
	_transition("In Repair", "Repair/Service Completed", "Repaired", "Maintenance User"),
	_transition("In Servicing", "Repair/Service Completed", "Serviced", "Maintenance User"),
	*[
		_transition(state, action, next_state, role)
		for state, action, next_state in (
			("In Repair", "Mark Unrepairable", "Unrepairable"),
			("In Servicing", "Mark Unserviceable", "Unserviceable"),
		)
		for role in ("Maintenance User", "Maintenance Manager")
	],
	# A manager may decide before anyone accepts the order.
	_transition(
		"Open", "Mark Unrepairable", "Unrepairable", "Maintenance Manager", "doc.order_type == 'Repair'"
	),
	_transition(
		"Open", "Mark Unserviceable", "Unserviceable", "Maintenance Manager", "doc.order_type == 'Service'"
	),
	*[
		_transition(state, "Proceed to Billing", "Ready to Bill", role)
		for state in ("Unrepairable", "Unserviceable")
		for role in ("Maintenance User", "Maintenance Manager")
	],
	_transition("Repaired", "Proceed to Billing", "Ready to Bill", "Maintenance User"),
	_transition("Serviced", "Proceed to Billing", "Ready to Bill", "Maintenance User"),
	_transition("Repaired", "Proceed to Billing", "Ready to Bill", "Maintenance Manager"),
	_transition("Serviced", "Proceed to Billing", "Ready to Bill", "Maintenance Manager"),
	_transition(
		"Ready to Bill",
		"Send for Delivery",
		"Waiting For Delivery",
		"Maintenance Manager",
		DELIVERY_CONDITION,
	),
	_transition("Ready to Bill", "Close", "Closed", "Maintenance Manager", "doc.sales_invoice"),
	*[
		_transition("Waiting For Delivery", "Dispatch", "Sent for Delivery", role, DELIVERY_CONDITION)
		for role in DISPATCH_ROLES
	],
	*[
		_transition("Waiting For Delivery", "Mark Delivered", "Delivered", role, DELIVERY_CONDITION)
		for role in DISPATCH_ROLES
	],
	*[
		_transition("Sent for Delivery", "Mark Delivered", "Delivered", role, DELIVERY_CONDITION)
		for role in DISPATCH_ROLES
	],
	_transition("Delivered", "Close", "Closed", "Maintenance Manager", "doc.sales_invoice"),
	*[
		_transition(state, "Cancel", "Cancelled", "Maintenance Manager")
		for state in ("Draft", "Open", "In Repair", "In Servicing")
	],
]

# Overhaul Order is not submittable: the workflow state alone says where an order is.
# Closed and Cancelled are final; the order controller refuses changes to them.
STATES = [
	{"state": "Draft", "doc_status": "0", "allow_edit": "Sales User"},
	{"state": "Draft", "doc_status": "0", "allow_edit": "Maintenance Manager"},
	{"state": "Open", "doc_status": "0", "allow_edit": "Maintenance User"},
	{"state": "Open", "doc_status": "0", "allow_edit": "Maintenance Manager"},
	{"state": "In Repair", "doc_status": "0", "allow_edit": "Maintenance User"},
	{"state": "In Repair", "doc_status": "0", "allow_edit": "Maintenance Manager"},
	{"state": "Repaired", "doc_status": "0", "allow_edit": "Maintenance User"},
	{"state": "Repaired", "doc_status": "0", "allow_edit": "Maintenance Manager"},
	{"state": "In Servicing", "doc_status": "0", "allow_edit": "Maintenance User"},
	{"state": "In Servicing", "doc_status": "0", "allow_edit": "Maintenance Manager"},
	{"state": "Serviced", "doc_status": "0", "allow_edit": "Maintenance User"},
	{"state": "Serviced", "doc_status": "0", "allow_edit": "Maintenance Manager"},
	{"state": "Unrepairable", "doc_status": "0", "allow_edit": "Maintenance User"},
	{"state": "Unrepairable", "doc_status": "0", "allow_edit": "Maintenance Manager"},
	{"state": "Unserviceable", "doc_status": "0", "allow_edit": "Maintenance User"},
	{"state": "Unserviceable", "doc_status": "0", "allow_edit": "Maintenance Manager"},
	{"state": "Ready to Bill", "doc_status": "0", "allow_edit": "Maintenance Manager"},
	{"state": "Waiting For Delivery", "doc_status": "0", "allow_edit": "Maintenance Manager"},
	{"state": "Waiting For Delivery", "doc_status": "0", "allow_edit": "Stock User"},
	{"state": "Waiting For Delivery", "doc_status": "0", "allow_edit": "Delivery User"},
	{"state": "Sent for Delivery", "doc_status": "0", "allow_edit": "Maintenance Manager"},
	{"state": "Sent for Delivery", "doc_status": "0", "allow_edit": "Stock User"},
	{"state": "Sent for Delivery", "doc_status": "0", "allow_edit": "Delivery User"},
	{"state": "Delivered", "doc_status": "0", "allow_edit": "Maintenance Manager"},
	{"state": "Closed", "doc_status": "0", "allow_edit": "System Manager"},
	{"state": "Cancelled", "doc_status": "0", "allow_edit": "System Manager"},
]


def _ensure_masters():
	for state in WORKFLOW_STATES:
		if not frappe.db.exists("Workflow State", state):
			frappe.get_doc({"doctype": "Workflow State", "workflow_state_name": state}).insert(
				ignore_permissions=True
			)
	for action in WORKFLOW_ACTIONS:
		if not frappe.db.exists("Workflow Action Master", action):
			frappe.get_doc({"doctype": "Workflow Action Master", "workflow_action_name": action}).insert(
				ignore_permissions=True
			)


def ensure_workflow():
	_ensure_masters()

	if frappe.db.exists("Workflow", WORKFLOW_NAME):
		workflow = frappe.get_doc("Workflow", WORKFLOW_NAME)
	else:
		workflow = frappe.new_doc("Workflow")
		workflow.workflow_name = WORKFLOW_NAME

	workflow.update(
		{
			"document_type": "Overhaul Order",
			"is_active": 1,
			"override_status": 0,
			"send_email_alert": 0,
			"workflow_state_field": "workflow_state",
		}
	)
	workflow.set("states", STATES)
	workflow.set("transitions", TRANSITIONS)
	workflow.save(ignore_permissions=True)


def remove_workflow():
	frappe.delete_doc("Workflow", WORKFLOW_NAME, force=True, ignore_permissions=True, ignore_missing=True)
	for state in WORKFLOW_STATES:
		if not frappe.db.exists("Workflow Document State", {"state": state}):
			frappe.delete_doc(
				"Workflow State", state, force=True, ignore_permissions=True, ignore_missing=True
			)
	for action in WORKFLOW_ACTIONS:
		if not frappe.db.exists("Workflow Transition", {"action": action}):
			frappe.delete_doc(
				"Workflow Action Master", action, force=True, ignore_permissions=True, ignore_missing=True
			)
