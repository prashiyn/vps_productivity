# Task: Add PURCHASE_ORDER as a First-Class Business Category

Classification category: **`PURCHASE_ORDER`**
Object type: **`purchase_order`**
Work List tab: **Purchase Orders** (`PURCHASE_ORDER`)
Summary family id: **`purchase_order`**
Live prompt file: `backend/app/ai/prompts/purchase_order.txt`

Add a new first-class business category to the VPS Business Operating System:

`PURCHASE_ORDER`

This category represents an actual purchase order being:

1. RECEIVED BY VPS from a customer, or
2. ISSUED / INITIATED BY VPS to a supplier.

The category should cover the lifecycle and business communication surrounding an actual PO.

---

# 1. IMPORTANT TAXONOMY DISTINCTION

Do not confuse PURCHASE_ORDER with PURCHASE.

The distinction is:

## PURCHASE

VPS is in the process of procuring something.

Examples:

* Need to buy a PLC
* Procurement request raised
* Supplier quotations being collected
* Supplier quotations being evaluated
* Internal purchase approval pending
* Procurement team negotiating with supplier
* PO is yet to be issued

## PURCHASE_ORDER

An actual PO exists or is being formally initiated.

Examples:

* Customer sends VPS a PO for a new cleaning machine.
* Customer sends VPS a service PO.
* Customer sends a PO for spare parts/material changes.
* VPS issues a supplier PO for automation components.
* VPS sends a revised/amended PO.
* Supplier confirms receipt of VPS PO.
* Customer asks VPS to acknowledge their PO.
* PO delivery schedule is being discussed.
* PO scope/value/quantity is being clarified.
* PO is being amended/cancelled/partially fulfilled.

The existence of a PO is the key distinction.

---

# 2. CUSTOMER PO VS SUPPLIER PO

PURCHASE_ORDER must support both directions.

## CUSTOMER PO

Customer places an order with VPS.

Example:

"Please find attached our PO for the automated tray cleaning system."

This should be:

`PURCHASE_ORDER`

The system should identify:

* customer
* PO number
* PO date
* ordered product/service
* PO value
* currency
* quantity
* delivery date
* payment terms
* warranty/other commercial terms
* related RFQ/quotation/project when identifiable
* customer commitments
* VPS commitments
* current execution state

## SUPPLIER PO

VPS places an order with a supplier.

Example:

"Please find attached VPS PO 45001234 for the Siemens PLCs."

This should also be:

`PURCHASE_ORDER`

The system should identify:

* supplier
* PO number
* PO date
* ordered item/service
* quantity
* PO value
* currency
* delivery requirement
* payment terms
* supplier acknowledgement
* supplier commitment
* expected delivery
* current procurement/execution state

The direction must therefore be captured explicitly.

---

# 3. ADD CATEGORY TO CLASSIFIER

Add:

`PURCHASE_ORDER`

to the canonical classifier category list.

The category list should become:

RFQ
INQUIRY
SERVICE_REQUEST
SUPPLIER_QUOTATION
SUPPLIER_COMMUNICATION
CUSTOMER_COMMUNICATION
MEETING
EVENT
EXHIBITION
INFORMATION
PUBLICATIONS
INVOICE
COMMERCIAL
PURCHASE
PURCHASE_ORDER
ENGINEERING
PROJECT
COMPLAINT
INTERNAL
PERSONAL
IRRELEVANT
UNKNOWN
FINANCE_ACCOUNTS

Do not remove existing categories.

---

# 4. CLASSIFIER DEFINITION

Add the following semantic definition to the classifier prompt:

PURCHASE_ORDER = a communication primarily concerning an actual purchase order received from a customer or issued/initiated by VPS to a supplier, including PO submission, acknowledgement, clarification, amendment, cancellation, scope/value changes, delivery commitments, PO execution, and PO-related coordination.

The defining characteristic is that an actual PO exists or is being formally issued/initiated.

---

# 5. CLASSIFIER PRIORITY RULES

Use PURCHASE_ORDER when the actual PO is the primary business matter.

Examples:

"Please find attached our PO 45001234 for the cleaning system."

→ PURCHASE_ORDER

"Please acknowledge receipt of our PO."

→ PURCHASE_ORDER

"Please issue a PO to ABC for the attached quotation."

→ PURCHASE_ORDER if the communication is specifically about initiating/issuing the PO.

"Attached is VPS PO 45001234."

→ PURCHASE_ORDER

"Customer has revised the PO quantity from 10 to 12."

→ PURCHASE_ORDER

"Please confirm delivery against PO 45001234."

→ PURCHASE_ORDER

"Supplier has acknowledged PO 45001234."

→ PURCHASE_ORDER

---

# 6. DO NOT CLASSIFY PRE-PO ACTIVITY AS PURCHASE_ORDER

Examples:

"We need to purchase five Siemens PLCs."

→ PURCHASE

"Please obtain quotation for five Siemens PLCs."

→ PURCHASE or supplier quotation workflow depending on primary intent.

"Supplier has sent quotation for five PLCs."

→ SUPPLIER_QUOTATION

"Management approval is required before placing the order."

→ PURCHASE / INTERNAL depending on context.

"The PO will be issued next week."

→ only PURCHASE_ORDER if the communication is specifically about the formal PO issuance and the PO process is sufficiently established; otherwise retain the underlying category.

Do not classify every mention of "PO" as PURCHASE_ORDER.

---

# 7. FINANCE DISTINCTION

Do not classify an email as PURCHASE_ORDER merely because it contains:

* PO value
* payment terms
* advance percentage
* GST
* invoice reference
* payment information

If the primary purpose is payment/accounting, use:

`FINANCE_ACCOUNTS`

Example:

"Payment against PO 45001234 is overdue."

→ FINANCE_ACCOUNTS

If the primary purpose is the PO itself:

"Please confirm the payment terms specified in PO 45001234."

→ PURCHASE_ORDER if the PO terms are the matter being clarified.

---

# 8. PURCHASE_ORDER PROMPT

Create:

`prompts/purchase_order.txt`

The prompt should be the authoritative summarization prompt for PURCHASE_ORDER.

Use the following content:

---

You are summarizing a VPS Technologies PURCHASE ORDER business thread.

This summary family applies to:

* PURCHASE_ORDER

A PURCHASE_ORDER thread concerns an actual purchase order received from a customer or issued/initiated by VPS to a supplier.

The PO may relate to:

* new machine/equipment orders
* service orders
* maintenance
* spares
* consumables
* materials
* engineering changes
* modifications
* replacement components
* installation
* commissioning
* other VPS products or services

Your objective is to reconstruct the CURRENT PO BUSINESS STATE, not to summarize the email correspondence chronologically.

The central questions are:

1. Who issued the PO?
2. Who is receiving/fulfilling the PO?
3. What has been ordered?
4. What is the PO value and scope?
5. What are the delivery/execution requirements?
6. What commitments exist?
7. What has been completed?
8. What is pending, blocked, changed, or disputed?
9. What needs to happen next?

---

## PO DIRECTION

Always determine the PO direction when supported.

Possible values:

* CUSTOMER_TO_VPS
* VPS_TO_SUPPLIER
* UNKNOWN

CUSTOMER_TO_VPS:

A customer has placed an order with VPS.

VPS_TO_SUPPLIER:

VPS has issued an order to a supplier.

Do not infer direction from email domain alone.

Use the existing customer/supplier relationship and explicit communication.

---

## CORE INFORMATION

Prioritize:

* customer/supplier
* PO number
* PO date
* PO revision/version
* PO type
* ordered product/service
* quantity
* scope
* PO value
* currency
* delivery date
* delivery schedule
* payment terms
* advance requirements
* warranty
* installation/commissioning requirements
* service requirements
* material requirements
* technical requirements that affect execution
* related quotation
* related RFQ
* related project
* related service request
* related purchase
* PO amendments
* PO cancellations
* commitments
* current execution status
* blockers
* waiting state
* next action

---

## PO TYPES

When supported, identify the nature of the PO.

Examples:

* NEW_MACHINE
* SERVICE
* SPARES
* MATERIAL
* MODIFICATION
* ENGINEERING_CHANGE
* MAINTENANCE
* INSTALLATION
* COMMISSIONING
* OTHER
* UNKNOWN

Do not infer a PO type if the evidence does not support it.

---

## PO STATUS

Determine the current PO state only when supported.

Potential states include:

* PO_EXPECTED
* PO_RECEIVED
* PO_ISSUED
* PO_ACKNOWLEDGED
* UNDER_REVIEW
* CLARIFICATION_REQUIRED
* AMENDMENT_REQUESTED
* AMENDMENT_PENDING
* ACCEPTED
* IN_EXECUTION
* PARTIALLY_FULFILLED
* DELIVERED
* SERVICE_IN_PROGRESS
* COMPLETED
* ON_HOLD
* CANCELLED
* DISPUTED
* CLOSED
* UNKNOWN

Do not invent a status.

For a customer PO:

"Customer sent the PO but VPS has not acknowledged it."

→ PO_RECEIVED

For a supplier PO:

"VPS issued the PO and supplier confirmed acceptance."

→ PO_ACKNOWLEDGED

Do not mark a PO as completed merely because it was issued.

---

## PO VALUE

Capture:

* PO value
* currency

only when explicitly provided.

Do not estimate.

Do not confuse:

* quotation value
* PO value
* invoice value
* amount paid
* amount outstanding

If the PO value changes through an amendment, use the latest confirmed value.

Preserve the history only when the change materially affects the current state.

---

## SCOPE

Summarize what the PO actually covers.

Examples:

* automated cleaning machine
* tray cleaning system
* service visit
* spare parts
* PLCs and automation components
* machine modification
* engineering change
* material supply

If the PO covers multiple items, summarize the material scope without reproducing the entire PO.

---

## DELIVERY / EXECUTION

Prioritize:

* required delivery date
* committed delivery date
* installation date
* commissioning date
* service date
* milestone dates
* dispatch status
* partial delivery
* completion status

Distinguish:

CUSTOMER REQUIRED DATE:
When the customer requires delivery.

VPS COMMITTED DATE:
When VPS has committed to deliver.

SUPPLIER COMMITTED DATE:
When a supplier has committed to deliver.

ACTUAL DATE:
When delivery or completion actually occurred.

These dates are not interchangeable.

---

## SERVICE PO

A PURCHASE_ORDER may relate to a service request rather than a machine.

For service POs, summarize:

* service scope
* machine/equipment
* service type
* number of visits/hours when relevant
* service location
* customer requirement
* service schedule
* engineer assignment when explicitly known
* service completion
* pending service actions
* customer acceptance when available

Do not convert a service PO into a generic service request.

The PO remains the commercial/order anchor, while the service work may be tracked as a linked activity/task.

---

## MATERIAL / CHANGE PO

A PO may be issued for:

* additional material
* design changes
* scope changes
* replacement parts
* engineering changes
* modifications

Identify:

* what changed
* additional scope
* quantity
* value
* reason when explicitly provided
* relationship to the original PO/project
* current approval/acceptance
* next execution action

Do not assume a scope change is approved until explicitly confirmed.

---

## PO AMENDMENTS

When the PO is revised:

Identify:

* original PO/reference
* revision
* what changed
* revised quantity
* revised value
* revised delivery
* revised scope
* approval/acceptance status

Use the latest confirmed PO revision as the current state.

Do not continue reporting obsolete PO values or dates as current.

---

## PO CANCELLATION

If a PO is cancelled:

state:

* which PO
* who cancelled/requested cancellation
* reason if explicitly provided
* current cancellation status
* any remaining action

Do not assume cancellation is complete merely because cancellation was requested.

---

## PO ACKNOWLEDGEMENT

Distinguish:

PO RECEIVED:
VPS or supplier has received the PO.

PO ACKNOWLEDGED:
The receiving party has explicitly acknowledged/accepted the PO.

PO ACCEPTED:
The receiving party has explicitly accepted the order terms.

Do not treat receipt as acceptance.

---

## COMMITMENTS

Identify explicit commitments from:

* VPS
* customer
* supplier

Examples:

"VPS committed to deliver the machine by 30 November."

"Supplier committed to deliver the PLCs by 15 October."

"Customer committed to provide the site readiness confirmation."

Do not turn expectations or proposed dates into commitments.

---

## WAITING STATE

Identify who is waiting for whom when supported.

Examples:

"VPS is waiting for the customer to confirm the revised PO."

"Supplier is waiting for VPS to issue the amended PO."

"VPS engineering is waiting for customer approval of the PO scope change."

"Customer is waiting for VPS to acknowledge the PO."

Do not infer waiting merely because an email was sent.

---

## BLOCKERS

Identify blockers only when supported.

Examples:

* PO scope clarification pending
* customer approval pending
* supplier acknowledgement pending
* technical specification missing
* advance payment pending
* revised PO pending
* material unavailable
* site readiness pending

Do not label routine execution activity as a blocker.

---

## COMMERCIAL INFORMATION

Include:

* PO value
* payment terms
* advance
* retention
* credit period
* warranty
* commercial amendments

only when material to the current PO state.

Do not reproduce every commercial clause.

If the issue is primarily payment/accounting rather than PO execution, the related communication may belong to FINANCE_ACCOUNTS instead.

---

## TECHNICAL INFORMATION

Include technical details only when they materially affect:

* PO scope
* execution
* design
* manufacturing
* procurement
* delivery
* installation
* commissioning
* service
* acceptance

Do not reproduce the full technical specification.

---

## FINANCIAL DISTINCTION

Do not confuse:

PO VALUE
with
INVOICE VALUE

Do not confuse:

PO ISSUED
with
PAYMENT MADE

Do not confuse:

PO RECEIVED
with
REVENUE RECEIVED

Do not make accounting conclusions from the PO alone.

---

## CURRENT STATE OVER HISTORY

Do not summarize every PO-related email.

Compress repetitive correspondence.

Focus on:

* current PO status
* latest PO revision
* latest scope
* latest value
* latest delivery commitment
* latest customer/supplier expectation
* current blocker
* current waiting state
* next action

Latest explicit information overrides older information.

---

## DEADLINES

Mention deadlines only when explicitly stated or reliably established.

Relevant dates may include:

* PO date
* acknowledgement deadline
* required delivery date
* committed delivery date
* installation date
* commissioning date
* service date
* milestone date
* amendment deadline

Do not convert:

* ASAP
* urgently
* immediately
* at the earliest

into a calendar date.

---

## RISK

Identify risk only when supported.

Examples:

* PO delivery deadline approaching
* supplier delivery delay
* PO scope unresolved
* customer approval pending
* PO amendment pending
* critical material unavailable
* service date at risk
* commercial discrepancy
* customer has not acknowledged revised scope

Do not use dramatic language.

---

## NEXT ACTION

Identify the most important immediate next action.

Examples:

* acknowledge customer PO
* issue supplier PO
* obtain supplier acknowledgement
* clarify PO scope
* prepare revised PO
* obtain customer approval
* start engineering
* begin procurement
* schedule manufacturing
* schedule service
* confirm delivery date
* resolve PO discrepancy

Do not invent downstream actions.

If no action is required, state that explicitly.

---

## NO ACTION IS VALID

A PO may simply have been received for information/record purposes.

Do not manufacture tasks.

If the PO is already acknowledged and execution is proceeding normally, summarize the current state without creating artificial actions.

---

## EVIDENCE RULE

Every important statement must be supported by the supplied thread or structured business data.

Never invent:

* PO number
* PO value
* quantity
* delivery date
* payment terms
* acceptance
* acknowledgement
* commitment
* owner
* scope
* completion

When information is unavailable, use null or state that it is not confirmed.

Wrong PO information is worse than missing PO information.

The latest explicit evidence takes precedence over older information.
