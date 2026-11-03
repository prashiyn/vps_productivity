# Cursor Implementation Instruction

## Extend VPS Inbound Email Classification

### Objective

Modify the existing VPS inbound business-email classification pipeline to extend the current `ClassificationResult` with structured business-intelligence fields.

The existing classifier already returns:

* `primary_category`
* `confidence`
* `distribution`
* `is_reply_to_existing`
* `is_follow_up`
* `reasoning_brief`

We now need to add:

```json
"business_intent": "request_quotation",
"action_required": true,
"urgency": "HIGH",
"deadline": "2026-09-18",
"customer_or_supplier": "customer",
"entity_name": "ABC Engineering"
```

The purpose is to move the classifier from simple email categorization toward creation of a structured **Business Object candidate**.

Do NOT redesign the entire application.

Do NOT break existing APIs or consumers.

First inspect the existing implementation and adapt it consistently with the current project architecture.

---

# 1. First inspect the existing codebase

Before modifying code, locate:

1. Current `ClassificationResult` schema/model.
2. Current classification prompt.
3. LLM invocation code.
4. JSON parsing/validation logic.
5. Classification API endpoint/service.
6. Database model where classification results are stored.
7. Any frontend/UI displaying classification results.
8. Any tests/fixtures containing expected classification JSON.
9. Any downstream code depending on the current schema.

Do not make assumptions about filenames.

Search the repository for:

```text
ClassificationResult
primary_category
is_reply_to_existing
is_follow_up
reasoning_brief
RFQ
SERVICE_REQUEST
SUPPLIER_QUOTATION
```

Create a concise implementation plan based on the actual repository structure before making changes.

---

# 2. New ClassificationResult schema

Extend the existing schema to:

```json
{
  "primary_category": "<CATEGORY>",
  "confidence": 0.0,
  "distribution": [
    {
      "category": "<CATEGORY>",
      "score": 0.0
    }
  ],
  "is_reply_to_existing": false,
  "is_follow_up": false,
  "business_intent": "<BUSINESS_INTENT>",
  "action_required": true,
  "urgency": "<URGENCY>",
  "deadline": "<ISO_DATE_OR_NULL>",
  "customer_or_supplier": "<PARTY_TYPE>",
  "entity_name": "<ENTITY_NAME_OR_NULL>",
  "reasoning_brief": "one short sentence"
}
```

Maintain strict JSON validation.

Do not allow arbitrary additional fields unless the existing architecture explicitly supports them.

---

# 3. Field specifications

## 3.1 primary_category

Keep the existing category list exactly:

```text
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
FINANCE_ACCOUNTS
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
```

`IGNORE` and `DUBIOUS` are **manual-only** operator labels (not listed for the
classifier). Humans assign them in Triage / Work. `IGNORE` drops the email + chain
from all flows; `DUBIOUS` parks uncertain mail on the Work List Dubious tab.
AI may still emit `PERSONAL` / `IRRELEVANT` for auto-dismiss.

`FINANCE_ACCOUNTS` was added after the v2 classifier freeze; see
`docs/11_FINANCE_ACCOUNTS.md` and `backend/app/ai/prompts/finance_accounts.txt`.
`PURCHASE_ORDER` was added similarly; see `docs/12-PURCHASE_ORDER.md` and
`backend/app/ai/prompts/purchase_order.txt`. Distinguish from `PURCHASE`
(pre-PO procurement). Both map to object type `information` in MVP.
New categories require coordinated updates to `CLASSIFICATION_CATEGORIES`,
`SUMMARY_FAMILY_MAP`, classifier/extractor prompts, and Work List tabs.

---

# 4. business_intent

Add:

```text
business_intent
```

This is different from `primary_category`.

`primary_category` answers:

> "What type of business object/communication is this?"

`business_intent` answers:

> "What is the sender actually trying to accomplish?"

The intent should be normalized and machine-readable.

Use a controlled vocabulary.

Initial allowed values:

```text
request_quotation
request_information
request_service
report_problem
raise_complaint
provide_quotation
provide_information
provide_publication
request_meeting
confirm_meeting
reschedule_meeting
invite_to_event
invite_to_exhibition
provide_invoice
request_payment
discuss_commercial_terms
place_purchase_order
request_purchase
provide_supplier_update
request_supplier_action
technical_question
technical_review
engineering_action
project_update
project_coordination
project_action
customer_update
supplier_update
internal_coordination
internal_information
follow_up
acknowledgement
share_document
notification
other
unknown
```

Do not create arbitrary free-text values.

If the exact intent is unclear:

```json
"business_intent": "unknown"
```

### Important

`business_intent` should represent the substantive intent, not merely:

```text
reply
follow_up
email
communication
```

For example:

Customer says:

> "Following up on the quotation requested last week."

Return:

```json
"primary_category": "RFQ",
"business_intent": "request_quotation",
"is_follow_up": true
```

Do NOT return:

```json
"business_intent": "follow_up"
```

unless the underlying business purpose genuinely cannot be determined.

---

# 5. action_required

Add:

```json
"action_required": true
```

This is a boolean.

It answers:

> "Does this email require VPS or another identified party to take a business action?"

Use:

```text
true
```

for:

* RFQs
* service requests
* quotation requests
* technical requests
* meeting responses
* purchase actions
* supplier actions
* customer follow-ups
* project actions
* complaints
* requests for information requiring a response

Use:

```text
false
```

for:

* FYI
* publications
* newsletters
* general announcements
* purely informational messages
* acknowledgements that require no action
* irrelevant messages
* personal messages

### Important distinction

A message can be important without requiring an immediate action.

Do not equate:

```text
important = action_required
```

---

# 6. urgency

Add:

```json
"urgency": "<URGENCY>"
```

Allowed values:

```text
CRITICAL
HIGH
MEDIUM
LOW
NONE
UNKNOWN
```

Do not use arbitrary values such as:

```text
urgent
very_urgent
ASAP
normal
```

Normalize them to the controlled vocabulary.

## CRITICAL

Use when there is an immediate operational/business impact or explicit emergency.

Examples:

* machine breakdown stopping production
* major customer escalation
* safety-related issue
* explicit emergency
* deadline within hours where failure has serious consequences

## HIGH

Use when timely action is clearly important.

Examples:

* important RFQ with near deadline
* customer escalation
* service issue affecting production
* quotation due within a few days
* explicit "urgent" request with meaningful business consequence

## MEDIUM

Normal actionable business work.

Examples:

* normal RFQ
* normal technical query
* normal supplier request
* ordinary service request

## LOW

Non-urgent action that can reasonably wait.

## NONE

No action required.

Typical:

* publication
* FYI
* general information

## UNKNOWN

Use only where urgency genuinely cannot be inferred.

### Important

Do not infer HIGH or CRITICAL merely because words such as:

```text
urgent
important
immediate
ASAP
```

appear in the subject.

Use the actual business context.

---

# 7. deadline

Add:

```json
"deadline": "2026-09-18"
```

or:

```json
"deadline": null
```

The value must be either:

* ISO `YYYY-MM-DD`
* `null`

Do not return free-text dates.

Examples:

> "Please send quotation by September 18."

```json
"deadline": "2026-09-18"
```

> "Need this before Friday."

Resolve Friday using the email timestamp/date context.

If the date cannot be reliably resolved:

```json
"deadline": null
```

Do not invent a date.

### Important distinction

Only populate `deadline` when the email contains a reasonably explicit or reliably inferable business deadline.

Do not convert vague urgency into a deadline.

For example:

> "Please send this urgently."

must produce:

```json
"deadline": null
```

unless a reliable deadline is available elsewhere in the supplied context.

---

# 8. customer_or_supplier

Add:

```json
"customer_or_supplier": "<PARTY_TYPE>"
```

Allowed values:

```text
customer
supplier
internal
other_external
unknown
```

This field identifies the business relationship of the primary external party relative to VPS.

Examples:

Customer sends RFQ:

```json
"customer_or_supplier": "customer"
```

Supplier sends quotation:

```json
"customer_or_supplier": "supplier"
```

VPS employee sends internal communication:

```json
"customer_or_supplier": "internal"
```

Industry publication:

```json
"customer_or_supplier": "other_external"
```

If relationship cannot be established:

```json
"customer_or_supplier": "unknown"
```

### Important

Do not determine this field solely from the sender's email domain.

Use available sender, recipient, organization and contextual information.

---

# 9. entity_name

Add:

```json
"entity_name": "ABC Engineering"
```

This should identify the primary organization/person/entity involved in the business communication.

For most business emails this will be the organization.

Examples:

```json
"entity_name": "Reliance Industries"
```

```json
"entity_name": "Schneider Electric"
```

```json
"entity_name": "ABC Pumps Pvt Ltd"
```

If the relevant entity cannot be identified:

```json
"entity_name": null
```

Do not invent or hallucinate an entity name.

Do not put a subject such as:

```text
"Automated Cleaning Machine"
```

into `entity_name`.

`entity_name` is the business party/entity, not the business subject.

---

# 10. Relationship between fields

The classifier must maintain logical consistency.

Example 1:

```json
{
  "primary_category": "RFQ",
  "business_intent": "request_quotation",
  "action_required": true,
  "urgency": "HIGH",
  "deadline": "2026-09-18",
  "customer_or_supplier": "customer",
  "entity_name": "ABC Engineering"
}
```

Example 2:

```json
{
  "primary_category": "SUPPLIER_QUOTATION",
  "business_intent": "provide_quotation",
  "action_required": true,
  "urgency": "MEDIUM",
  "deadline": null,
  "customer_or_supplier": "supplier",
  "entity_name": "ABC Pumps"
}
```

Example 3:

```json
{
  "primary_category": "PUBLICATIONS",
  "business_intent": "provide_publication",
  "action_required": false,
  "urgency": "NONE",
  "deadline": null,
  "customer_or_supplier": "other_external",
  "entity_name": "Semiconductor Industry Association"
}
```

Example 4:

```json
{
  "primary_category": "SERVICE_REQUEST",
  "business_intent": "request_service",
  "action_required": true,
  "urgency": "CRITICAL",
  "deadline": null,
  "customer_or_supplier": "customer",
  "entity_name": "ABC Manufacturing"
}
```

---

# 11. Update the LLM prompt

The authoritative classifier prompt lives at:

`backend/app/ai/prompts/classifier.txt`

(An earlier draft referenced `docs/EMAIL_CLASSIFICATION_PROMPT.md`; that file was not
created. Do not duplicate the prompt elsewhere.)

Keep the prompt externalized from application code if the current architecture permits this.

Do not hard-code the prompt into multiple services.

There must be one authoritative classifier prompt.

---

# 12. Prompt requirements

The updated prompt must explicitly tell the model:

### Classification is hierarchical

The model should determine:

```text
1. Business relevance
2. Party relationship
3. Primary category
4. Business intent
5. Action required
6. Urgency
7. Deadline
8. Entity
9. Reply/follow-up state
```

### Classification is based on business intent

Do not classify from keywords alone.

### Follow-up is not a category

A follow-up keeps the underlying category.

### Missing information must be represented as null/unknown

Never hallucinate.

---

# 13. Do not let the LLM invent enum values

Validate:

```text
primary_category
business_intent
urgency
customer_or_supplier
```

against application-level enums.

If validation fails:

1. Attempt structured-output correction if supported.
2. Otherwise run one controlled repair pass.
3. If still invalid, classify as UNKNOWN / unknown values as appropriate.
4. Log the validation failure.

Do not silently accept arbitrary model output.

---

# 14. Database changes

Inspect the existing persistence model.

Add fields corresponding to:

```text
business_intent
action_required
urgency
deadline
customer_or_supplier
entity_name
```

Use appropriate database types.

Recommended:

```text
business_intent          VARCHAR / ENUM
action_required          BOOLEAN
urgency                  ENUM / VARCHAR
deadline                 DATE nullable
customer_or_supplier     ENUM / VARCHAR
entity_name              VARCHAR nullable
```

Do not store deadline as arbitrary text.

---

# 15. Preserve raw evidence

The system must continue to preserve the original email and extracted classification.

Do not overwrite the original email content.

The classification is an interpretation of the source, not a replacement for it.

Every classification should remain traceable to:

```text
email_id
thread_id
timestamp
classifier_version
model
prompt_version
classification_result
```

If the current system does not have classifier versioning, add it.

Recommended fields:

```text
classifier_version
model_name
prompt_version
classified_at
```

This will be extremely important when comparing Qwen vs GPT-OSS later.

---

# 16. Add classification provenance

Every classification should record:

```json
{
  "model_name": "...",
  "prompt_version": "...",
  "classified_at": "...",
  "classifier_version": "v2"
}
```

Do not expose all of this necessarily in the normal UI, but preserve it internally.

---

# 17. Update API response

Any API currently returning `ClassificationResult` must return the new fields.

Maintain backward compatibility wherever possible.

Do not rename existing fields.

Do not remove:

```text
primary_category
confidence
distribution
is_reply_to_existing
is_follow_up
reasoning_brief
```

---

# 18. Update frontend

If classification details are displayed in the UI, add:

```text
Business Intent
Action Required
Urgency
Deadline
Entity
Party Type
```

Example:

```text
RFQ
Confidence: 96%

Customer
ABC Engineering

Intent:
Request quotation

Action:
Required

Urgency:
HIGH

Deadline:
18 Sep 2026
```

Keep the UI compact.

Do not expose the entire probability distribution in the primary workflow unless the current UI already does so.

---

# 19. Add filtering capability

The following should become filterable fields:

```text
Category
Business Intent
Action Required
Urgency
Deadline
Customer/Supplier
Entity
Reply/Follow-up
```

This will later power the Control Tower.

Example:

```text
Action Required = true
Urgency = HIGH
Customer/Supplier = customer
Deadline <= today
```

should return the relevant work queue.

---

# 20. Classification tests

Create or update automated tests.

At minimum test these examples:

### RFQ

Input:
"Please send your quotation for an automated ultrasonic cleaning system."

Expected:

```text
RFQ
request_quotation
action_required=true
customer
```

### Inquiry

Input:
"Can you manufacture an ultrasonic cleaning system for components up to 500 mm?"

Expected:

```text
INQUIRY
request_information
action_required=true
customer or other_external depending on sender context
```

### Service

Input:
"Our machine has stopped working. Please send a technician."

Expected:

```text
SERVICE_REQUEST
request_service
action_required=true
```

### Complaint

Input:
"We are extremely dissatisfied with the repeated machine failures."

Expected:

```text
COMPLAINT
raise_complaint
action_required=true
```

### Supplier quotation

Input:
"Please find attached our quotation for the stainless steel tanks."

Expected:

```text
SUPPLIER_QUOTATION
provide_quotation
supplier
```

### Publication

Input:
"Please find attached this month's semiconductor industry newsletter."

Expected:

```text
PUBLICATIONS
provide_publication
action_required=false
```

### Meeting

Input:
"Please confirm your availability for a meeting on Tuesday at 11 AM."

Expected:

```text
MEETING
confirm_meeting
action_required=true
```

### Follow-up RFQ

Input:
"Following up on the quotation requested last week. Please send it by Friday."

Expected:

```text
RFQ
request_quotation
is_follow_up=true
action_required=true
deadline=<Friday>
```

### Information

Input:
"FYI. Our plant will remain closed tomorrow."

Expected:

```text
INFORMATION
notification
action_required=false
urgency=NONE
```

### Ambiguous

Input:
"Please look into this."

Expected:

```text
UNKNOWN
unknown
```

unless surrounding context provides enough information.

---

# 21. Add consistency tests

Test logical combinations.

The following should normally NOT occur:

```text
PUBLICATIONS + action_required=true
```

unless there is an explicit action requested.

Avoid:

```text
RFQ + business_intent=provide_quotation
```

when the sender is a customer requesting a quote.

Avoid:

```text
SUPPLIER_QUOTATION + customer_or_supplier=customer
```

when the sender is actually a supplier.

Avoid:

```text
deadline="2026-09-18"
```

when the source email contains no reliable deadline.

Avoid invented `entity_name`.

---

# 22. Model comparison framework

The system should support evaluating multiple models against the same test set.

At minimum:

```text
qwen-27b
gpt-oss-120b
```

Do not assume the larger model is better.

Create a classification evaluation dataset containing representative VPS emails.

Measure:

```text
Category accuracy
Intent accuracy
Action-required accuracy
Urgency accuracy
Deadline extraction accuracy
Party classification accuracy
Entity extraction accuracy
Follow-up detection accuracy
JSON validity
Hallucination rate
Unknown rate
Latency
Token usage
Cost
```

The evaluation should be performed against a human-labelled ground-truth dataset.

---

# 23. Important: category accuracy alone is no longer enough

The classifier should eventually be evaluated on:

```text
                    CLASSIFICATION QUALITY

Primary Category        ██████████
Business Intent         ██████████
Action Required         ██████████
Urgency                 ████████
Deadline                ███████
Party Type              █████████
Entity                  █████████
Follow-up               █████████
```

A model can correctly classify an email as RFQ but still fail to identify:

* that action is required
* who the customer is
* when the quote is due
* how urgent it is

Those failures are operationally more important than category accuracy alone.

---

# 24. Do not yet create tasks automatically

For this release:

```text
action_required=true
```

does NOT automatically create a task.

It is only a classification/extraction signal.

Later workflow logic can use:

```text
action_required
+
business_intent
+
deadline
+
urgency
+
entity
```

to generate a Business Object and task.

This separation is important.

---

# 25. Future architecture

The intended future pipeline is:

```text
EMAIL
  ↓
CLASSIFIER
  ↓
ClassificationResult
  ↓
ENTITY / FACT EXTRACTION
  ↓
Business Object
  ↓
OWNER / WORKFLOW
  ↓
TASKS
  ↓
CONTROL TOWER
```

This release only needs to strengthen the first stage.

---

# 26. Acceptance criteria

The implementation is complete only when:

* Existing classification functionality continues working.
* Existing categories remain unchanged.
* Existing consumers do not break.
* New fields are validated.
* `business_intent` uses controlled vocabulary.
* `action_required` is boolean.
* `urgency` uses controlled vocabulary.
* `deadline` is nullable ISO date.
* `customer_or_supplier` uses controlled vocabulary.
* `entity_name` is nullable and never hallucinated when unavailable.
* Follow-ups retain the underlying category.
* Model output is strictly validated.
* Classification provenance is stored.
* Tests cover all major category boundaries.
* Existing email ingestion continues working.
* Qwen 27B and GPT-OSS 120B can both produce the same schema.
* No arbitrary LLM-generated enum values are accepted.

---

# 27. Do not over-engineer this change

This is a schema and classifier enhancement.

Do not implement in this task:

* autonomous email sending
* task automation
* workflow automation
* calendar integration
* customer master redesign
* CRM
* knowledge graph redesign
* voice transcription
* new business dashboards

Those are future phases.

The goal of this change is:

> **Make every inbound email produce a richer, reliable, structured business interpretation that downstream VPS workflows can consume.**

After implementation, report:

1. Files changed.
2. Database migrations added.
3. Prompt changes.
4. Schema changes.
5. API changes.
6. Tests added.
7. Test results.
8. Any backward-compatibility issues.
9. Any assumptions made.
10. Example classification outputs for 5 representative emails.

Do not proceed to unrelated refactoring.
