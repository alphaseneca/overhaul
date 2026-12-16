# Working with other apps

Overhaul never imports another custom app. It hands off through standard
ERPNext documents, so it works the same whether or not other apps are installed.

| Need | Overhaul creates | Then |
|---|---|---|
| Courier delivery | Delivery Note | *Create > Shipment* on the Delivery Note. A courier app such as logistics_integration books it. |
| Own riders | Delivery Note | Add it to a Delivery Trip. The trip is recorded on the order. |
| Payment | Sales Invoice | Collect payment with a Payment Entry, in POS, or through a payment app such as payments_integration. |
| Payroll | Additional Salary (HRMS) | Paid in the next payroll run. |

Every document Overhaul creates carries an `overhaul_order` link, so other apps
and reports can find the order behind it.
