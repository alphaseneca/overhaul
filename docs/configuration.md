# Configuration

Everything below is set in the desk; nothing requires a code change.

## Overhaul Settings

| Field | Purpose |
|---|---|
| Front Desk Charge | Fixed charge added to every new order, billed on its own invoice line. |
| Front Desk Charge Item | Non-stock item used for that invoice line. |
| Parts Price List | Rates for parts used on orders (`Overhaul Parts` by default). Kept separate from the retail price list used in POS; a part without a price here is billed at zero and flagged. |
| Order ID Prefix | Prefix of the Order IDs given to customers, `OH` by default (`OH2611220001`). |
| Maximum Units per Batch | Most units one batch can hold. Default 15 (`0x1`..`0xF`). |
| In-House Parts Warehouse | Workshop store, used for In-House parts. |
| On-Site Parts Warehouse | Field vehicle stock, used for On-Site parts. |
| Post-Delivery Follow-Up | Days after delivery, the role that gets the call task, and the note template. |
| Commission | Enable/disable, salary component (empty: Service Commission, created with the first commission), and whether it is paid on Delivered or Closed. |
| Send Push Notifications | Push to phones when Frappe's push relay is enabled. |

## Catalogue

1. **Devices** are ERPNext **Item Groups** ticked *Repair and Service Device*. Groups
   are categories; leaf groups are devices. Each leaf device picks a **Default
   Repair Item** and **Default Service Item** from the Items of that group
   (Oven: Oven - Repairing, Oven - Servicing), whose price is the default
   charge. A **Device Category** must be chosen before the **Device** on an order.
   Saving a device creates its two Items, "<device> - Repairing" and
   "<device> - Servicing" (not stock), in its own group and links them; a default that is
   already set is kept. Only groups ticked *Repair and Service Device* get them: an unticked
   group gets no Items, and ticking it later and saving creates them then. The tick follows the
   tree: saving a ticked category ticks every group under it, and a group made or moved under a
   ticked category is ticked too. Unticking a category unticks the groups under it. An unticked
   device's two Items are disabled, not deleted, and are enabled again when it is ticked again. Renaming a device renames its two Items; turning
   a device into a category (Is Group) disables them. Categories (groups
   that hold other groups) get none. Give each a price: on the Item, Connections > Item Price > +, Price List
   *Standard Selling* (Selling Settings' default), Rate.
   A group created under a device category is ticked automatically. A device group
   may hold other Items too, such as ovens for sale or oven parts; only the two
   chosen Items are charged for repair and service.
2. **Brands** are ERPNext's own Brand list (Stock > Brand), shared with Items.
   A brand needs no Item: Sales User and Maintenance Manager add a new one
   straight from the order's Brand field.

Serialised items of a device group are registered as **Overhaul Customer
Devices** when sold. Follow-up interval and action are set on the device's Item Group (categories have none).

## Pricing

An order's total is:

| Part | Source | Who sees it |
|---|---|---|
| Front desk charge | Overhaul Settings, frozen when the order is created | Everyone |
| Repair or service | The device's Default Repair or Default Service Item at its price in the default selling price list; a different price for one job is set on the Sales Invoice line | Everyone |
| Parts | Quantity x rate from the parts price list, frozen when added | Managers, front desk, accounts |

Technician commission is a percentage of the order's repair or service line as billed on
its submitted Sales Invoice, and needs
HRMS. The percentages (direct and assisted) are set on the technician's **Designation**
(e.g. Electronics Technicians and Mechanical Technicians), so changing a designation's percentage
changes the commission on orders accepted after it without colliding with other departments.
Commission is added to payroll as **Additional Salary** when the order reaches the state chosen in
Overhaul Settings.

## Technicians

Overhaul uses standard ERPNext **Employee Group**, **Designation**, and **Employee Grade** with zero custom fields on Employee:

- **Service Mode Groups**: Assign the employee to `In-House Technicians`, `On-Site Technicians`, or both in **Employee Group**. A technician can only accept and see open jobs matching their assigned group. Technicians not assigned to any group cannot accept jobs.
- **Commission Rates**: The employee's **Designation** (e.g. Electronics Technician II, Mechanical Technician II) sets the direct and assisted commission percentages (`overhaul_accepted_technician_commission_percent` and `overhaul_assistant_technician_commission_percent`). Designation is mandatory to accept orders.
- **Seniority**: the employee's **Employee Grade** (HRMS) is the company-wide seniority ladder and has nothing to do with commission. Overhaul creates no grades or designations; the organisation keeps its own.
- **Role**: Assign the standard **Maintenance User** role.

## Notifications

Every message about an order is an ordinary Frappe **Notification** (document
type Overhaul Order), created when Overhaul is installed. They belong to the
site from then on: change the wording, recipients or conditions in
**Notification**, or untick **Enabled**. Updates of Overhaul never overwrite
them; a deleted one is created again on the next migrate.

Desk bell messages, enabled from the start:

A recipient role must be able to read Overhaul Orders; the bell shows the order's details.

Maintenance Manager and Sales User get every stage, so the workshop and the
front desk can follow each order.

| Notification | Sent when the order is | To |
|---|---|---|
| Overhaul Order Queued | Open (new, or released by a technician, with the reason) | Maintenance Manager, Sales User |
| Overhaul Order Accepted | In Repair / In Servicing | Maintenance Manager, Sales User |
| Overhaul Order Work Completed | Repaired / Serviced | Maintenance Manager, Sales User |
| Overhaul Order Ready to Bill | Ready to Bill | Maintenance Manager, Sales User |
| Overhaul Order Ready for Delivery | Waiting For Delivery | Maintenance Manager, Sales User, Stock User, Delivery User |
| Overhaul Order Out for Delivery | Sent for Delivery | Maintenance Manager, Sales User |
| Overhaul Order Delivered | Delivered | Maintenance Manager, Sales User |
| Overhaul Order Closed | Closed | Maintenance Manager, Sales User |
| Overhaul Order Cancelled | Cancelled | Maintenance Manager, Sales User, and the order's assignees |

A technician who accepts an order is assigned to it with Frappe's **Assign
To**, and so is an assistant technician (through the Employee's **User ID**).
The order is then in their **ToDo** list. Release removes the assignment;
Closed and Cancelled close it. Tick **Send To All Assignees** on a Notification
to reach them.

Messages to the order's customer, by SMS to the order's **Customer Mobile** and
by email to its **Customer Email**. Both are read from the customer's primary
Contact each time the order is saved, so a number changed on the Contact is used
from the next stage on. Each stage has one SMS and one email
Notification, named "Overhaul Order Customer SMS - ..." and "Overhaul Order
Customer Email - ...":

| Stage | Sent when the order is |
|---|---|
| Received | Open |
| Work Completed | Repaired / Serviced |
| Out for Delivery | Sent for Delivery |
| Closed | Closed |
| Cancelled | Cancelled |

The wording follows the order: repair or service, in-house or on-site, pickup
and delivery. Messages end with the name of the **Default Company** from
**Global Defaults** and, when set, that Company's **Phone No**. To change the
wording, edit the Notification in the desk; updates never overwrite it.
Customer messages are installed disabled: set up the channel first,
then tick **Enabled** on the ones you want.

- SMS: set up your provider in **SMS Settings** (gateway URL, message and
  receiver parameters, any API key as a parameter or header), or install an
  app that provides Frappe's `send_sms` hook. Sent messages appear in
  **SMS Log**.
- Email: add an **Email Account** with outgoing email enabled.

A new job (an order that reaches Open) goes to every technician who can take
it: users with the Maintenance User role whose Employee is in the matching
**Employee Group** (In-House Technicians or On-Site Technicians). They get a
desk bell and, when SMS Settings are set up, an SMS to the Employee's cell
number. Failures appear in **Error Log**.

## Phone push notifications

Every Overhaul Order notification on a user's bell is also pushed to their
phone when **Send Push Notifications** is ticked in Overhaul Settings and the
relay is enabled:

1. Make the site reachable over HTTPS (for example through a Cloudflare tunnel).
2. In **Push Notification Settings**, enable the relay.
3. Set `push_relay_server_url` in the site config if you run your own relay.
4. Users enable notifications from their browser or the Frappe mobile app.

## Print formats

Overhaul installs these printer command formats for Overhaul Order while Printer Integration is
installed. Printer Integration writes their commands and sends them to the printer.

| Print format | Printer | For |
|---|---|---|
| Overhaul Service Receipt ESC POS | Receipt 80 mm (ESC/POS) | Given to the customer at intake: company name and phone, barcode of the order ID, order and device details, reported issue, front desk charge |
| Overhaul Device Sticker TSPL | Label 60 × 40 mm (TSPL) | Stuck on the device: company name and phones, customer, device and brand, intake date and time, a Technical Support QR code with the company's contact card, barcode of the order ID |

They print the default company (Global Defaults) and use no Letter Head.

To print or reprint one at any time, open the order, click the printer icon and choose the format;
it goes to the LAN printer of that language. Sales User, Maintenance User, Maintenance Manager and
System Manager may print orders. A site that changed Overhaul Order's permissions in Role
Permissions Manager keeps its own rows: tick **Print** there.

Their **Raw Commands** are the printer's own commands (ESC/POS, or TSPL in dots at 203 dpi), so a
business changes the text, positions and fonts in **Print Format**. They are created once; an update
of Overhaul never overwrites them. Printer Integration's README lists the helpers they use.

The QR code on the device sticker is a contact card (vCard) that a phone saves
as a contact. It holds only the default company's name and phone numbers (the
Company's **Phone No.** and the **Phone** of its primary company Address), so the
code stays coarse enough to scan at a glance. Change these on the Company and
its Address; no print format edit is needed. The TSPL sticker follows TSC's
TSPL/TSPL2 programming manual and lays out the label in dots at 203 dpi.

## Website access for customers

A customer files and follows orders on the website with an ordinary ERPNext
website login:

1. Make a **User** for the customer's person, with User Type **Website User** and
   the standard **Customer** role.
2. On the **Customer**, add that user in the **Portal Users** tab (ERPNext's own
   table). Any customer type can be linked, and one Customer can have several users.
   A user acts for one Customer: if several Customers list the same user, the one
   that added it first is used.

Only the Customer's Portal Users table gives access; a matching email address does
not. A website user cannot create a Customer or change who is linked. Their
**My Account** area then shows:

| Page | Shows |
|---|---|
| Service Orders (`/service-orders`) | Their orders with status (Received, In Service, Ready, In Delivery, Delivered, Cancelled) and, once Ready to Bill, the cost breakdown |
| My Devices (`/my-devices`) | Their registered devices |
| Account Summary (`/account-summary`) | Billed, paid and outstanding totals with the invoices behind them |
| New Service Request (`/repair-order/new`) | The request form (a Frappe Web Form; edit its wording under **Web Form**) |

Technician names, internal notes and part costs before billing are never shown.
Invoice download and online payment of the outstanding total are not available yet.
