"""Overhaul Order workflow states."""

ACTIVE_WORK_STATES = ("In Repair", "In Servicing")
DONE_WORK_STATES = ("Repaired", "Serviced")
# A device that could not be repaired or serviced; it is still billed and returned.
NOT_FIXED_STATES = ("Unrepairable", "Unserviceable")

WORKFLOW_STATES = (
	"Draft",
	"Open",
	"In Repair",
	"Repaired",
	"In Servicing",
	"Serviced",
	"Unrepairable",
	"Unserviceable",
	"Ready to Bill",
	"Waiting For Delivery",
	"Sent for Delivery",
	"Delivered",
	"Closed",
	"Cancelled",
)

WORKFLOW_ACTIONS = (
	"Submit to Queue",
	"Accept Order",
	"Release",
	"Repair/Service Completed",
	"Mark Unrepairable",
	"Mark Unserviceable",
	"Proceed to Billing",
	"Send for Delivery",
	"Dispatch",
	"Mark Delivered",
	"Close",
	"Cancel",
)


def is_active_work_state(state):
	return state in ACTIVE_WORK_STATES


def is_done_work_state(state):
	return state in DONE_WORK_STATES


def is_not_fixed_state(state):
	return state in NOT_FIXED_STATES


def not_fixed_action(order_type):
	"""The workflow action that marks an order Unrepairable or Unserviceable."""
	return "Mark Unrepairable" if order_type == "Repair" else "Mark Unserviceable"
