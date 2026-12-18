"""Register customer devices when serialised items of a repair and service Item Group are sold."""

import frappe
from frappe.utils import add_days, cint, getdate

from overhaul.overhaul.queries import _get_device_category_ancestry


def _get_val(obj, key, default=None):
	"""Extract attribute or key safely from either a dict, _dict, or Frappe Document."""
	if hasattr(obj, "get"):
		val = obj.get(key)
		if val is not None:
			return val
	return getattr(obj, key, default)


def _bulk_map(doctype, names, fields, key="name"):
	if not names:
		return {}
	rows = frappe.get_all(doctype, filters={key: ("in", sorted(names))}, fields=fields)
	return {row[key]: row for row in rows}


def on_sales_document_submit(doc, method=None):
	"""Auto-register Overhaul Customer Devices when serialized items in repair and service Item Groups are sold."""
	if cint(_get_val(doc, "is_return")):
		return

	items = _get_val(doc, "items")
	if not items or callable(items):
		return

	posting_date = _get_val(doc, "posting_date") or frappe.utils.today()
	customer = _get_val(doc, "customer")
	if not customer:
		return

	doctype_name = _get_val(doc, "doctype") or "Sales Invoice"
	doc_name = _get_val(doc, "name")
	doc_exists = bool(
		doc_name
		and doctype_name in ("Sales Invoice", "Delivery Note")
		and frappe.db.exists(doctype_name, doc_name)
	)

	item_codes = {_get_val(item, "item_code") for item in items if _get_val(item, "item_code")}
	items_by_code = _bulk_map(
		"Item",
		item_codes,
		["name", "item_group", "warranty_period", "brand", "item_name"],
	)

	group_names = set()
	for item in items:
		item_code = _get_val(item, "item_code")
		group = _get_val(item, "item_group") or items_by_code.get(item_code, {}).get("item_group")
		if group:
			group_names.add(group)

	groups_by_name = _bulk_map(
		"Item Group",
		group_names,
		[
			"name",
			"overhaul_device",
			"overhaul_followup_days",
			"overhaul_enable_followup",
		],
	)

	prepared = []
	all_serials = set()
	for item in items:
		item_code = _get_val(item, "item_code")
		if not item_code:
			continue
		item_meta = items_by_code.get(item_code, {})
		item_group = _get_val(item, "item_group") or item_meta.get("item_group")
		ig_fields = groups_by_name.get(item_group) if item_group else None
		if not ig_fields or not ig_fields.get("overhaul_device"):
			continue
		serial_nos = _extract_serial_numbers(item)
		if not serial_nos:
			continue
		all_serials.update(serial_nos)
		prepared.append((item, item_code, item_group, item_meta, ig_fields, serial_nos))

	if not prepared:
		return

	existing_devices = _bulk_map(
		"Overhaul Customer Device",
		all_serials,
		["name", "serial_number"],
		key="serial_number",
	)
	serial_docs = _bulk_map("Serial No", all_serials, ["name", "warranty_expiry_date"])

	for item, item_code, item_group, item_meta, ig_fields, serial_nos in prepared:
		# A Customer Device needs a Device Category; a device outside every category is not registered,
		# so the sale still goes through.
		if not _get_device_category_ancestry(item_group).get("device_category"):
			continue
		item_warranty_days = cint(item_meta.get("warranty_period")) or 0
		item_brand = item_meta.get("brand")
		item_name = _get_val(item, "item_name") or item_meta.get("item_name") or item_code
		interval_days = cint(ig_fields.get("overhaul_followup_days")) or 180
		enable_followup = cint(ig_fields.get("overhaul_enable_followup", 1))

		for sn in serial_nos:
			device_name = existing_devices.get(sn, {}).get("name")
			serial_info = serial_docs.get(sn)
			created = _register_customer_device(
				customer=customer,
				item_group=item_group,
				item_code=item_code,
				model_name=item_name,
				brand=item_brand,
				serial_number=sn,
				doctype_name=doctype_name,
				doc_name=doc_name,
				doc_exists=doc_exists,
				posting_date=posting_date,
				item_warranty_days=item_warranty_days,
				enable_followup=enable_followup,
				interval_days=interval_days,
				existing_device_name=device_name,
				serial_info=serial_info,
			)
			existing_devices[sn] = {"name": created, "serial_number": sn}


def _extract_serial_numbers(item_row):
	"""Extract serial numbers from an item row using ERPNext's standard helpers."""
	serial_nos = []

	# Check direct serial_no string
	raw_sn = _get_val(item_row, "serial_no")
	if raw_sn:
		try:
			from erpnext.stock.doctype.serial_no.serial_no import get_serial_nos

			extracted = get_serial_nos(raw_sn)
			if extracted:
				serial_nos.extend(extracted)
		except Exception:
			pass

		if not serial_nos:
			serial_nos.extend([s.strip() for s in str(raw_sn).replace("\n", ",").split(",") if s.strip()])

	# Check serial_and_batch_bundle (ERPNext v15/v16)
	bundle_id = _get_val(item_row, "serial_and_batch_bundle")
	if bundle_id and frappe.db.exists("Serial and Batch Bundle", bundle_id):
		bundle_doc = frappe.get_doc("Serial and Batch Bundle", bundle_id)
		if hasattr(bundle_doc, "get_serial_nos"):
			bundle_sns = bundle_doc.get_serial_nos()
			if bundle_sns:
				serial_nos.extend(bundle_sns)

	return list(dict.fromkeys(serial_nos))


def _register_customer_device(
	customer,
	item_group,
	item_code,
	model_name,
	brand,
	serial_number,
	doctype_name,
	doc_name,
	doc_exists,
	posting_date,
	item_warranty_days,
	enable_followup,
	interval_days,
	existing_device_name=None,
	serial_info=None,
):
	"""Insert or update Overhaul Customer Device with its sale and follow-up dates."""
	if existing_device_name:
		device = frappe.get_doc("Overhaul Customer Device", existing_device_name)
	else:
		device = frappe.new_doc("Overhaul Customer Device")
		device.customer = customer
		device.serial_number = serial_number

	device.customer = customer
	device.device = item_group
	device.item_code = item_code
	device.model_name = model_name
	if brand:
		device.brand = brand
	device.serial_no = serial_number if serial_info else None

	if doc_exists and doctype_name == "Sales Invoice":
		device.sales_invoice = doc_name
	elif doc_exists and doctype_name == "Delivery Note":
		device.delivery_note = doc_name

	if not device.purchase_date:
		device.purchase_date = posting_date
		device.purchase_year = getdate(posting_date).year

	# Compute warranty expiry date before setting has_warranty
	if not device.warranty_expiry_date:
		if serial_info and serial_info.get("warranty_expiry_date"):
			device.warranty_expiry_date = serial_info["warranty_expiry_date"]
		elif item_warranty_days:
			device.warranty_expiry_date = add_days(posting_date, item_warranty_days)

	device.has_warranty = 1 if device.warranty_expiry_date else 0

	# Schedule the post-sales follow-up
	if enable_followup and not device.next_followup_date:
		device.next_followup_date = add_days(posting_date, interval_days)
		device.followup_status = device.followup_status or "Pending"

	device.save(ignore_permissions=True)
	return device.name
