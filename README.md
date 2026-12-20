# Overhaul

Repair and service management for ERPNext v16: intake at the front desk or
on the website, a self-assign technician queue, parts requests, work logs,
technician commission, billing, delivery and post-sales follow-up.

Overhaul builds on standard ERPNext documents (Customer, Address, Employee,
Material Request, Stock Entry, Sales Invoice, Delivery Note, Delivery Trip) and
does not depend on any other custom app.

## Features

- **Intake**: Repair or Service orders, In-House or On-Site, with a device
  catalogue (Device Category > Device, both ERPNext Item Groups); each device is billed
  with its own "<device> - Repairing" and "<device> - Servicing" Items. The device tick follows
  the tree: tick a category and every group under it becomes a device; untick, rename or turn a
  device into a category and its Items are disabled or renamed to match.
- **Batches**: tick *Batch Intake* on a new order to book up to 15 units at
  once under one batch id, numbered `0x1`..`0xF`, invoiced and delivered
  together or one by one.
- **Technician queue**: new jobs notify every eligible technician; the first to
  accept takes the job. The technician's Employee Group (In-House Technicians,
  On-Site Technicians or both) decides which jobs they see.
- **Work logs and commission**: time is logged per work session; the accepted and
  assistant technicians earn the commission percentages of their Designation,
  paid through HRMS payroll.
- **Parts**: technicians request parts, stores issue them. Part rates are hidden
  from technicians (permlevel 1).
- **Billing and delivery**: one-click Sales Invoice and Delivery Note. Courier
  shipping, payment collection and POS are left to the ERPNext documents created
  here, so any courier or payment app can work from them.
- **Notifications**: desk bell, SMS and email through Frappe
  Notifications that the business edits; phone push through Frappe's relay.
- **Print formats**: with Printer Integration, an 80 mm ESC/POS service receipt and a
  60 × 40 mm TSPL device sticker with the order's barcode and a company contact QR code.
- **Website access for customers**: users listed in a Customer's Portal Users tab
  file service requests, see their registered devices, and track their orders and
  balance.
- **Pricing**: front desk charge + the device's repair or service Item at its ERPNext
  price + parts from a separate parts price list; commission on the repair or service
  line as billed on the Sales Invoice.
- **Follow-up**: post-delivery checks and post-sales maintenance reminders.

## Requirements

- Frappe and ERPNext `version-16`
- HRMS `version-16` (commission is paid through payroll)

Frappe installs these first when they are missing, and does not let them be uninstalled
while this app is installed.

## Install

```bash
bench get-app https://github.com/alphaseneca/overhaul.git --branch main
bench --site <site> install-app overhaul
```

Then open **Overhaul Settings** and work through [docs/configuration.md](docs/configuration.md).

## Documentation

- [Configuration](docs/configuration.md)
- [Roles and permissions](docs/roles.md)
- [Order workflow](docs/workflow.md)
- [Working with other apps](docs/integrations.md)

## Development

```bash
pre-commit install
bench --site <site> set-config allow_tests true
bench --site <site> run-tests --app overhaul
```

## License

GNU General Public License v3.0. See [license.txt](license.txt).
