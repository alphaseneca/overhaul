app_name = "overhaul"
app_title = "Overhaul"
app_publisher = "alphaseneca"
app_description = (
	"Equipment repair, on-site servicing, technician management and customer follow-up for ERPNext"
)
app_email = "87013161+alphaseneca@users.noreply.github.com"
app_license = "gpl-3.0"
app_logo_url = "/assets/overhaul/images/overhaul.svg"
# Frappe installs these first and refuses to uninstall them while this app is installed.
required_apps = ["erpnext", "hrms"]

add_to_apps_screen = [
	{
		"name": "overhaul",
		"logo": "/assets/overhaul/images/overhaul.svg",
		"title": "Overhaul",
		"route": "/desk/overhaul",
		"has_permission": "overhaul.overhaul.access.has_app_permission",
	}
]

portal_menu_items = [
	{"title": "Service Orders", "route": "/service-orders", "role": "Customer"},
	{"title": "Account Summary", "route": "/account-summary", "role": "Customer"},
	{"title": "New Service Request", "route": "/repair-order/new", "role": "Customer"},
]

update_website_context = "overhaul.overhaul.permissions.limit_order_web_form"

app_include_js = "overhaul.bundle.js"
doctype_js = {"Item Group": "public/js/item_group.js"}
app_include_css = "overhaul.bundle.css"

jinja = {
	"methods": [
		"overhaul.overhaul.service_receipt.service_receipt_blocks",
		"overhaul.overhaul.device_sticker.device_sticker_label",
		"overhaul.overhaul.device_sticker.device_sticker_context",
	]
}

# Printer command formats render with Printer Integration's Jinja methods; it installs them while it is installed.
printer_integration_command_print_formats = ["overhaul/command_print_format"]


after_install = "overhaul.setup.install.after_install"
after_migrate = "overhaul.setup.install.after_migrate"
before_uninstall = "overhaul.setup.uninstall.before_uninstall"
before_tests = "overhaul.tests.utils.before_tests"

doc_events = {
	"Customer": {
		"validate": "overhaul.overhaul.permissions.validate_customer_portal_users",
	},
	"Overhaul Order": {
		"before_insert": "overhaul.overhaul.permissions.set_website_order_defaults",
		"on_update": "overhaul.overhaul.notifications.on_order_update",
	},
	"Overhaul Customer Device": {
		"before_insert": "overhaul.overhaul.permissions.set_website_device_defaults",
	},
	"Sales Invoice": {
		"validate": "overhaul.overhaul.access.validate_order_links",
		"on_submit": [
			"overhaul.overhaul.invoicing.on_sales_invoice_submit",
			"overhaul.overhaul.device_registration.on_sales_document_submit",
		],
		"on_cancel": "overhaul.overhaul.invoicing.on_sales_invoice_cancel",
	},
	"Delivery Note": {
		"validate": "overhaul.overhaul.access.validate_order_links",
		"on_submit": [
			"overhaul.overhaul.delivery.on_delivery_note_submit",
			"overhaul.overhaul.device_registration.on_sales_document_submit",
		],
		"on_cancel": "overhaul.overhaul.delivery.on_delivery_note_cancel",
	},
	"Delivery Trip": {
		"on_submit": "overhaul.overhaul.delivery.on_delivery_trip_submit",
		"on_update_after_submit": "overhaul.overhaul.delivery.on_delivery_trip_update_after_submit",
		"on_cancel": "overhaul.overhaul.delivery.on_delivery_trip_cancel",
	},
	"Shipment": {
		"on_submit": "overhaul.overhaul.delivery.on_shipment_event",
		"on_update_after_submit": "overhaul.overhaul.delivery.on_shipment_event",
		"on_cancel": "overhaul.overhaul.delivery.on_shipment_cancel",
	},
	"Comment": {
		"after_insert": "overhaul.overhaul.delivery.on_shipment_comment",
	},
	"Material Request": {
		"validate": "overhaul.overhaul.access.validate_order_links",
		"on_submit": "overhaul.overhaul.parts.on_material_request_submit",
		"on_cancel": "overhaul.overhaul.parts.on_material_request_cancel",
	},
	"Stock Entry": {
		"validate": "overhaul.overhaul.access.validate_order_links",
	},
	"Notification Log": {
		"after_insert": "overhaul.overhaul.notifications.push_notification_log",
	},
	"Item Group": {
		"before_insert": "overhaul.overhaul.device_catalogue.inherit_device_flag",
		"on_update": "overhaul.overhaul.device_catalogue.make_device_items",
	},
	"ToDo": {
		"validate": "overhaul.overhaul.assignment.keep_technician_todo",
		"on_trash": "overhaul.overhaul.assignment.keep_technician_todo",
	},
}

permission_query_conditions = {
	"Overhaul Order": "overhaul.overhaul.permissions.order_permission_query",
	"Overhaul Customer Device": "overhaul.overhaul.permissions.device_permission_query",
	"Customer": "overhaul.overhaul.permissions.customer_permission_query",
	"Address": "overhaul.overhaul.permissions.address_permission_query",
}

has_permission = {
	"Overhaul Order": "overhaul.overhaul.permissions.order_has_permission",
	"Overhaul Customer Device": "overhaul.overhaul.permissions.device_has_permission",
	"Customer": "overhaul.overhaul.permissions.customer_has_permission",
	"Address": "overhaul.overhaul.permissions.address_has_permission",
}

scheduler_events = {
	"daily": [
		"overhaul.overhaul.follow_ups.process_delivered_order_followups",
		"overhaul.overhaul.follow_ups.process_device_followups",
	],
}
