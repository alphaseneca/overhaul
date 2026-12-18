# Order workflow

```
Draft --Submit to Queue--> Open --Accept Order--> In Repair / In Servicing
  In Repair / In Servicing --Repair/Service Completed--> Repaired / Serviced
  In Repair / In Servicing --Release (reason required)--> Open
  In Repair --Mark Unrepairable (reason required)--> Unrepairable
  In Servicing --Mark Unserviceable (reason required)--> Unserviceable
  Open --Mark Unrepairable / Mark Unserviceable--> Unrepairable / Unserviceable   (Maintenance Manager)
  Repaired / Serviced / Unrepairable / Unserviceable --Proceed to Billing--> Ready to Bill
  Ready to Bill --Send for Delivery--> Waiting For Delivery     (Delivery to Customer only)
  Waiting For Delivery --Dispatch--> Sent for Delivery --Mark Delivered--> Delivered --Close--> Closed
  Waiting For Delivery --Mark Delivered--> Delivered        (delivered without a trip or Shipment)
  Ready to Bill --Close--> Closed            (On-Site and collected orders)
  Draft / Open / In Repair / In Servicing --Cancel--> Cancelled
```

- **Accept** claims the order for the technician making the transition.
- **Completed** requires at least one finished work session: the technician uses **Start Work** and **End Work** in the order's Actions menu.
- **Release** in the Actions menu asks for a reason and records it in the Release
  Logs, with who released. The technician releases their own order; a Maintenance
  Manager uses Release to take a technician off an order.
- A technician leaves an order only through Release. Removing the assignment in
  the sidebar, closing or deleting the to-do, or changing the Accepted Technician
  field is refused. The accepted technician or a Maintenance Manager adds and
  removes the assistant technician; the order's timeline records the change.
- **Mark Unrepairable** (repair orders) and **Mark Unserviceable** (service
  orders) ask for a **Not Fixed Reason** (the business edits its choices in
  Customize Form) and take the explanation in **Resolution Notes**, required for
  Other. The repair or service is not charged, so
  no commission is paid; the front desk charge and the parts already used are
  billed, and used parts do not go back to stock.
- Only an order ticked **Delivery to Customer** enters the delivery states.
  Submitting its Sales Invoice moves an In-House order there by itself. Other
  orders go from Ready to Bill to Closed when the customer collects the device.
- Delivery uses ERPNext's own documents. Create the **Delivery Note** from the
  order, then **Create > Delivery Trip** (own rider) or **Create > Shipment**
  (courier) on the Delivery Note:
  - Submitting the Delivery Trip or Shipment does **Dispatch**.
  - Ticking **Visited** on the trip's stop, or the Shipment reaching Delivered or
    Completed, does **Mark Delivered**.
  - Cancelling the trip, Shipment or Delivery Note returns the order to Waiting
    For Delivery.
- **Dispatch** and **Mark Delivered** are also in the Actions menu for a
  manager, storekeeper or delivery person, for a delivery made without a trip.

An order is never submitted: the workflow state alone says where it is, so
prints never show "DRAFT". Closed and Cancelled orders are final and cannot be
edited.

The workflow is kept in code (`overhaul/setup/workflow.py`) and restored on
every migrate.
