# Roles and permissions

Overhaul uses ERPNext's standard roles and creates no roles or role profiles.
Give users these roles directly or through ERPNext's standard role profiles
(for example `Sales`, `Inventory`, `Accounts`).

| Workshop Function | Standard ERPNext Role | Standard Built-in Profile | Can |
|---|---|---|---|
| Front Desk | `Sales User` | `Sales` | Take walk-ins, create customers and orders, create Delivery Notes. |
| Technician | `Maintenance User` | — | Accept jobs matching service mode, log repair sessions, request parts. |
| Workshop Manager | `Maintenance Manager` | — | Everything above plus cost review, cancellations, dispatch, and settings. |
| Stores / Parts | `Stock User` | `Inventory` | Issues spare parts from stock, receives inventory. |
| Billing / Accounts | `Accounts User` | `Accounts` | Creates and submits Sales Invoices and Payment Requests. |
| Dispatch / Delivery | `Delivery User` | — | Submits Delivery Notes, manages delivery trips. |
| Customer (website) | `Customer` | — | Website only: files requests and tracks the devices and orders of the Customer that lists them in Portal Users. |

ERPNext lets only Accounts User and Accounts Manager create a Sales Invoice, and
**Create Sales Invoice** on an order also needs write on the order. Give the user who
bills orders both `Sales User` and `Accounts User`.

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
| Maintenance Manager | Customer | Read, Write, Create | Intake and customer edits |
| Maintenance Manager | Brand | Read, Create | Adding a brand |
| Maintenance Manager | Employee | Select | Assigning technicians |
| Maintenance Manager | Material Request, Stock Entry, Delivery Note, Sales Invoice | Read | Reviewing costs and documents |
| Maintenance Manager | Delivery Trip, Shipment | Read, Write, Create | Dispatch |
| Customer | Customer | Read | Website: their own Customer |
| Customer | Brand | Read | Website: device brands |

ERPNext already gives every user read, write and create on Address; Overhaul limits
website customers to their own Customer's addresses.

Do not give technicians read on Material Request, Stock Entry, Sales Invoice or
Delivery Note: their item rows show rates.

## What is enforced

- Technicians have the `Maintenance User` role:
  - They request parts from the order; they cannot create Material Requests, Stock
    Entries, Sales Invoices or Delivery Notes themselves.
  - Part rates and prices are at permission level 1, so technicians do not see them.
  - They see their own orders and the open jobs of their **Employee Group**
    (`In-House Technicians`, `On-Site Technicians`), and accept only those jobs.
  - While commission is enabled, they need a **Designation** to accept a job: it
    sets their commission percentages.
- Website customers have the `Customer` role and see only the orders, devices and
  addresses of the Customer that lists them in Portal Users.
