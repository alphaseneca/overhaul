# Roles and permissions

Overhaul relies 100% on native standard ERPNext roles without any custom roles or custom role profiles.
Assign standard ERPNext roles directly to users or use ERPNext's standard role profiles (e.g. `Sales`, `Inventory`, `Accounts`).

| Workshop Function | Standard ERPNext Role | Standard Built-in Profile | Can |
|---|---|---|---|
| Front Desk | `Sales User` | `Sales` | Take walk-ins, create customers and repair orders, view deliveries. |
| Technician | `Maintenance User` | — | Accept jobs matching service mode, log repair sessions, request parts. |
| Workshop Manager | `Maintenance Manager` | — | Everything above plus cost review, cancellations, dispatch, and settings. |
| Stores / Parts | `Stock User` | `Inventory` | Issues spare parts from stock, receives inventory. |
| Billing / Accounts | `Accounts User` | `Accounts` | Submits the Sales Invoices that a Sales User creates from orders; does not open orders. |
| Dispatch / Delivery | `Delivery User` | — | Submits Delivery Notes, manages delivery trips. |
| Customer (website) | `Customer` | — | Website only: files requests and tracks the devices and orders of the Customer that lists them in Portal Users. |

## Permissions to set

Overhaul creates no roles and adds no permissions to ERPNext's doctypes. Its own
doctypes are open to the roles above. ERPNext's standard permissions do not cover
everything the workflow touches, so set these in **Role Permissions Manager**
(level 0):

| Role | Doctype | Rights | Needed for |
|---|---|---|---|
| Sales User | Sales Invoice | Read | Opening the order's invoice |
| Sales User | Material Request | Read | Seeing an order's part requests |
| Sales User | Employee | Select | Choosing a technician |
| Sales User | Brand | Create | Adding a brand at intake |
| Maintenance User | Customer | Read | Reading the order's customer |
| Maintenance User | Brand | Read | Reading the device brand |
| Maintenance User | Employee | Select | Technician fields on the order |
| Maintenance Manager | Customer, Address | Read, Write, Create | Intake and customer edits |
| Maintenance Manager | Brand | Read, Create | Adding a brand |
| Maintenance Manager | Employee | Select | Assigning technicians |
| Maintenance Manager | Material Request, Stock Entry, Delivery Note, Sales Invoice | Read | Reviewing costs and documents |
| Maintenance Manager | Delivery Trip, Shipment | Read, Write, Create | Dispatch |
| Stock User, Delivery User | Address | Read | Submitting a Delivery Note (ERPNext renders the address) |
| Customer | Customer | Read | Website: their own Customer |
| Customer | Address | Read, Write, Create | Website: their own addresses and new requests |
| Customer | Brand | Read | Website: device brands |

Do not give technicians read on Material Request, Stock Entry, Sales Invoice or
Delivery Note: their item rows show rates.

## What is enforced

- Technicians have native `Maintenance User` role:
  - Can read `Item` but cannot create Material Requests, Stock Entries, Sales Invoices, or Delivery Notes directly.
  - Part rates and pricing sit at permlevel 1 (hidden/read-only for technicians).
  - Can only see and accept jobs matching their assigned standard **Employee Group** (`In-House Technicians` or `On-Site Technicians`).
  - Cannot take jobs without an assigned **Designation** (determines technician commission level).
- Front Desk users have standard `Sales User` role.
- Managers have standard `Maintenance Manager` role.
- Website customers have the standard `Customer` role and see only the orders, devices and addresses of the Customer that lists them in Portal Users.
