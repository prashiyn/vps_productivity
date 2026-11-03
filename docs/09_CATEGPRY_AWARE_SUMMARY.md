# Task: Implement Category-Aware Business Thread Summarization Pipeline

You are working on the VPS Technologies Business Operating System.

The repository already contains an email classification and extraction pipeline and an existing thread summarization pipeline.

We have now redesigned summarization so that different business categories use different summarization instructions.

Your job is to implement this architecture cleanly into the EXISTING codebase.

IMPORTANT:

* Do NOT rewrite the existing architecture unnecessarily.
* Do NOT replace the prompt text that already exists in the `prompts/` directory.
* The prompt files have already been edited by the product owner.
* Treat the existing prompt files as authoritative.
* First inspect the existing summarization implementation, prompt loading mechanism, LLM service, schemas, tests and database/business-object flow.
* Reuse existing abstractions wherever possible.
* Make the smallest coherent production-ready change.
* Do not modify unrelated functionality.

---

# 1. BUSINESS OBJECTIVE

The system receives business emails and groups them into business threads.

The existing pipeline is conceptually:

Email
→ Classification
→ Extraction
→ Business Object
→ Thread
→ Summary

We are now making summarization CATEGORY-AWARE.

The summarizer must not treat all business threads identically.

For example:

RFQ:
focus on customer opportunity, requirements, quotation state, deadline, commercial value, waiting state and next action.

SERVICE_REQUEST:
focus on equipment/problem, troubleshooting, diagnosis, resolution, customer expectation and next service action.

ENGINEERING / PROJECT:
focus on technical scope, engineering progress, decisions, dependencies, blockers and next deliverable.

MEETING / EVENT / EXHIBITION:
focus on purpose, participants, schedule, decisions, commitments, actions and preparation/follow-up.

PERSONAL / IRRELEVANT / UNKNOWN:
remain conservative and must not manufacture business actions.

The summarization system should therefore select a summary-family prompt based on the classified category.

---

# 2. EXISTING PROMPT FILES

The following files already exist under:

`prompts/`

Treat their contents as authoritative.

DO NOT rewrite their contents.

## Base summarizer

```text
prompts/summarizer_base_prompt.txt
```

This is the common/base summarization instruction.

## Commercial / customer family

```text
prompts/commercial_buisness.txt
```

Applies to:

```text
RFQ
INQUIRY
COMMERCIAL
CUSTOMER_COMMUNICATION
```

Note: preserve the existing filename exactly, including the spelling `buisness`.

Do not rename it unless the repository already has a prompt-loading convention that requires a rename.

## Engineering / project family

```text
prompts/engineering_project.txt
```

Applies to:

```text
ENGINEERING
PROJECT
```

## Meeting / events family

```text
prompts/meeting_events.txt
```

Applies to:

```text
MEETING
EVENT
EXHIBITION
```

## Service / complaints family

```text
prompts/service_complaints.txt
```

Applies to:

```text
SERVICE_REQUEST
COMPLAINT
```

## Personal / irrelevant / unknown family

```text
prompts/personal_irrelevant_unknown.txt
```

Applies to:

```text
PERSONAL
IRRELEVANT
UNKNOWN
```

## Production structure prompt

```text
prompts/production_structure_summarizer.txt
```

This is the production structured summarizer instruction.

It defines the production output structure for the summarization engine.

Use it according to the existing architecture and do not duplicate its schema unnecessarily elsewhere.

---

# 3. CATEGORIES

The complete classifier category list is:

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

The category-to-family mapping MUST be explicit and centralized.

Do not scatter category checks across multiple files.

---

# 4. REQUIRED CATEGORY → SUMMARY FAMILY MAPPING

Implement a single authoritative mapping in `backend/app/ai/summary_families.py`
(`SUMMARY_FAMILY_MAP` + `FAMILY_PROMPT_FILES`). Prompt filenames on disk:

| Family id | File |
|---|---|
| `commercial_business` | `commercial_business.txt` |
| `service_complaints` | `service_and_complaints.txt` |
| `engineering_project` | `engineering_project.txt` |
| `meeting_events` | `meeting_events.txt` |
| `supplier_procurement` | `supplier_procurement.txt` |
| `finance_accounts` | `finance_accounts.txt` |
| `purchase_order` | `purchase_order.txt` |
| `information_internal` | `information_internal.txt` |
| `personal_irrelevant_unknown` | `personal_irrelevant_unknown.txt` |

```python
SUMMARY_FAMILY_MAP = {
    "RFQ": "commercial_business",
    "INQUIRY": "commercial_business",
    "COMMERCIAL": "commercial_business",
    "CUSTOMER_COMMUNICATION": "commercial_business",

    "SERVICE_REQUEST": "service_complaints",
    "COMPLAINT": "service_complaints",

    "ENGINEERING": "engineering_project",
    "PROJECT": "engineering_project",

    "MEETING": "meeting_events",
    "EVENT": "meeting_events",
    "EXHIBITION": "meeting_events",

    "SUPPLIER_QUOTATION": "supplier_procurement",
    "SUPPLIER_COMMUNICATION": "supplier_procurement",
    "PURCHASE": "supplier_procurement",

    "PURCHASE_ORDER": "purchase_order",

    "INVOICE": "finance_accounts",
    "FINANCE_ACCOUNTS": "finance_accounts",

    "INFORMATION": "information_internal",
    "PUBLICATIONS": "information_internal",
    "INTERNAL": "information_internal",

    "PERSONAL": "personal_irrelevant_unknown",
    "IRRELEVANT": "personal_irrelevant_unknown",
    "UNKNOWN": "personal_irrelevant_unknown",
}
```

Shared layers: `summarizer_base_prompt.txt` + JSON contract from
`production_structure_summarizer.txt` (from `OUTPUT FORMAT` onward).

Authoritative finance/accounts family body: `docs/11_FINANCE_ACCOUNTS.md`
(mirrored in `backend/app/ai/prompts/finance_accounts.txt`).
Authoritative purchase-order family body: `docs/12-PURCHASE_ORDER.md`
(mirrored in `backend/app/ai/prompts/purchase_order.txt`).
Unused on disk (do not load): `summarizer.txt`, `suplier_procurement.txt` (typo duplicate).

Note: docs/08 originally referenced `EMAIL_CLASSIFICATION_PROMPT.md`; that file was not
created. The live classifier prompt remains `backend/app/ai/prompts/classifier.txt`.

The actual implementation language/framework should follow the repository's existing conventions.

Do NOT assume Python if this part of the application is TypeScript, etc.

---

# 5. MISSING FAMILIES MUST BE HANDLED EXPLICITLY

All classifier categories now have a family prompt on disk (see §4). Supplier and
information categories map to `supplier_procurement` / `information_internal`.

Before adding new categories:

1. Search the repository for existing prompts covering these categories.
2. Search existing code for category-specific summarization logic.
3. Search for existing prompt names that may already cover these categories.
4. Search tests/fixtures for expected routing.

If suitable existing prompts are found, use them.

If no suitable prompts exist:

DO NOT silently route these categories to an unrelated prompt family.

Instead:

* create an explicit `UNIMPLEMENTED_SUMMARY_FAMILY` / fallback state according to existing architecture, OR
* add a clearly documented TODO/configuration error.

Prefer a safe generic summarizer fallback only if the existing application architecture already has such a fallback.

The system must never accidentally treat supplier procurement correspondence as customer commercial correspondence simply because a prompt is missing.

At the end of implementation, report exactly which categories have production prompt coverage.

---

# 6. PROMPT LOADING ARCHITECTURE

Inspect how prompts are currently loaded.

Prefer a structure similar to:

```text
PromptRegistry
    ↓
get_summary_prompt(category)
    ↓
base prompt + family prompt + production structure prompt
```

Do not hard-code large prompt strings inside application code.

The `.txt` files in `prompts/` should remain the source of truth.

The code should load them through the repository's existing prompt-loading mechanism.

If no prompt registry exists, create a small centralized abstraction.

For example:

```text
get_summary_prompt(category)
```

or the equivalent appropriate to the repository.

The rest of the summarization pipeline should not need to know filenames.

---

# 7. PROMPT COMPOSITION

The intended logical composition is:

```text
BASE SUMMARIZER
+
CATEGORY/FAMILY INSTRUCTIONS
+
PRODUCTION STRUCTURE INSTRUCTIONS
+
INPUT DATA
```

However, inspect the actual contents of the three prompt layers before implementing.

Do not blindly concatenate prompts if `production_structure_summarizer.txt` already contains or references the base prompt.

Avoid duplicated instructions.

The final prompt sent to the LLM should have a clear hierarchy.

Recommended conceptual order:

```text
1. Base role / core summarization rules
2. Category-family-specific rules
3. Production output/schema rules
4. Structured business object information
5. ClassificationResult
6. ExtractionResult
7. Thread content
```

If the current repository uses a different but sound prompt architecture, preserve it.

---

# 8. INPUT TO THE SUMMARIZER

The summarizer should receive as much structured context as already exists.

Inspect the existing implementation and include, where available:

### Classification

```text
primary_category
confidence
business_intent
action_required
urgency
deadline
customer_or_supplier
entity_name
is_reply_to_existing
is_follow_up
```

### Extraction

Include the existing ExtractionResult fields such as:

```text
organization_name
contact_name
intent
priority
deadline
product_requested
technical_requirements
requested_actions
missing_information
estimated_value
currency
attachments_referenced
summary_one_liner
extra_fields
```

### Business Object

Include existing fields such as:

```text
object_id
category
status
owner
priority
created_at
updated_at
due_date
organization
contact
estimated_value
```

Only include fields that actually exist in the repository.

Do not invent a new database schema merely for summarization.

### Thread

Include the relevant thread messages.

The summarizer must retain the existing thread/message ordering convention.

Ensure the latest message is clearly identifiable.

If the existing system already provides chronological messages, preserve that.

Do not reverse or reorder messages unless the existing LLM interface requires it.

---

# 9. IMPORTANT: LATEST MESSAGE WINS

The summarizer must understand thread chronology.

Inspect how thread messages are currently passed to the LLM.

Make the latest/current message obvious.

Recommended representation:

```text
THREAD MESSAGES

[Message 1]
Date:
From:
Subject:
Body:

[Message 2]
Date:
From:
Subject:
Body:

...

[LATEST MESSAGE]
Date:
From:
Subject:
Body:
```

If the existing implementation already has a reliable representation, preserve it.

The summarizer must not treat an old quoted email inside a newer reply as the latest business state.

---

# 10. DO NOT LET THE LLM MUTATE THE DATABASE DIRECTLY

The summarizer is an interpretation layer.

It must NOT directly perform database updates.

The flow should remain:

```text
Input
  ↓
LLM
  ↓
validated structured output
  ↓
application validation
  ↓
database update / persistence
```

Do not allow the LLM to directly execute:

* SQL
* database mutations
* task creation
* owner assignment
* email sending
* status transitions

unless an existing separately controlled workflow explicitly performs those actions.

---

# 11. STRUCTURED OUTPUT

Inspect:

```text
prompts/production_structure_summarizer.txt
```

and determine the intended schema.

Use that schema as the authoritative output contract.

The target conceptual structure is:

```json
{
  "summary": "string",
  "current_status": "string|null",
  "waiting_for": {
    "party_waiting": "VPS|CUSTOMER|SUPPLIER|OTHER|NONE|UNKNOWN",
    "waiting_on": "string|null",
    "waiting_from": "string|null"
  },
  "blocker": "string|null",
  "next_action": "string|null",
  "risk": "string|null",
  "important_deadline": "YYYY-MM-DD|null",
  "commitments": [
    {
      "party": "VPS|CUSTOMER|SUPPLIER|OTHER",
      "commitment": "string",
      "deadline": "YYYY-MM-DD|null"
    }
  ]
}
```

BUT:

If `production_structure_summarizer.txt` defines a different schema, follow the prompt file and the repository's existing schema.

Do not create a second competing schema.

---

# 12. SCHEMA VALIDATION

The application must validate the LLM output before using it.

Inspect the existing validation framework.

If the project uses:

* Pydantic
* Zod
* JSON Schema
* TypeScript interfaces + runtime validation
* another existing validation mechanism

use the existing mechanism.

The validator should reject malformed responses such as:

```text
plain text when JSON is expected
invalid JSON
missing required fields
wrong data types
invalid enum values
invalid commitment structures
invalid deadline formats
```

Do not rely solely on the prompt to guarantee valid JSON.

---

# 13. LLM FAILURE HANDLING

Inspect the existing LLM abstraction and follow its retry/error conventions.

The summarization layer should handle:

### Invalid JSON

Retry using the existing structured-output/retry mechanism if available.

### LLM timeout

Use existing retry behavior.

### Empty response

Treat as a summarization failure, not as a valid empty summary.

### Validation failure

Do not persist invalid structured data.

### Prompt loading failure

Fail loudly and clearly.

Do not silently use an unrelated category prompt.

### Unknown category

Use the `PERSONAL / IRRELEVANT / UNKNOWN` family only for:

```text
UNKNOWN
```

Do not automatically route arbitrary invalid category strings there without logging the problem.

---

# 14. CATEGORY ROUTING MUST BE TESTABLE

Create or update unit tests for the mapping.

At minimum verify:

```text
RFQ → commercial_business
INQUIRY → commercial_business
COMMERCIAL → commercial_business
CUSTOMER_COMMUNICATION → commercial_business

SERVICE_REQUEST → service_complaints
COMPLAINT → service_complaints

ENGINEERING → engineering_project
PROJECT → engineering_project

MEETING → meeting_events
EVENT → meeting_events
EXHIBITION → meeting_events

PERSONAL → personal_irrelevant_unknown
IRRELEVANT → personal_irrelevant_unknown
UNKNOWN → personal_irrelevant_unknown
```

Also test every remaining category and confirm that it is either:

1. mapped to an existing family, or
2. explicitly identified as missing/unimplemented.

There must be no silent default.

---

# 15. TEST PROMPT SELECTION, NOT JUST STRING OUTPUT

Tests should verify that the correct prompt family is selected.

For example:

```text
category = RFQ
→ commercial_buisness.txt loaded

category = SERVICE_REQUEST
→ service_complaints.txt loaded

category = PROJECT
→ engineering_project.txt loaded

category = MEETING
→ meeting_events.txt loaded

category = PERSONAL
→ personal_irrelevant_unknown.txt loaded
```

The tests should not depend on exact full prompt text.

They should verify:

* correct prompt file
* correct family
* correct composition
* required production structure included

---

# 16. ADD REPRESENTATIVE SUMMARIZATION FIXTURES

Create or update test fixtures using realistic VPS business examples.

Do not use only toy examples.

At minimum create:

### RFQ

A customer requests an automated cleaning system with technical requirements and a quotation deadline.

Expected behavior:

* identify opportunity
* identify current quotation status
* identify missing information
* identify customer/VPS waiting state
* identify deadline
* identify next action

### Service request

Customer reports a machine cleaning-performance problem.

Expected behavior:

* identify equipment
* identify symptom
* distinguish confirmed diagnosis from suspected cause
* identify service status
* identify next action

### Complaint

Customer escalates repeated machine failure.

Expected behavior:

* capture dissatisfaction factually
* identify unresolved issue
* identify VPS commitment if present
* identify next corrective action

### Supplier quotation

Supplier sends quotation.

Expected behavior:

* supplier identified
* quoted item identified
* value captured if present
* delivery/validity captured
* internal decision/action identified

If there is currently no supplier prompt, this test should expose that gap rather than hide it.

### Engineering

Technical discussion around machine design/change.

Expected behavior:

* technical decision
* open issue
* engineering deliverable
* blocker
* next action

### Project

Multi-step customer project.

Expected behavior:

* current project state
* milestone
* dependency
* blocker
* next milestone/action

### Meeting

Upcoming customer meeting.

Expected behavior:

* purpose
* participants
* preparation
* expected decision/action

### Meeting after completion

Meeting minutes containing decisions and action items.

Expected behavior:

* decisions
* commitments
* owners
* deadlines
* follow-up

### Information

Information-only message.

Expected behavior:

* summarize information
* do not manufacture an action

### Personal / irrelevant

Expected behavior:

* conservative
* no invented business action

---

# 17. IMPORTANT TEST: STALE INFORMATION

Create a test where an old message says:

```text
Quotation due 10 September.
```

and the latest message says:

```text
Customer has extended the quotation deadline to 25 September.
```

Expected result:

```text
important_deadline = 2026-09-25
```

and NOT:

```text
2026-09-10
```

This is one of the most important tests in the entire summarization system.

---

# 18. IMPORTANT TEST: WAITING STATE

Create tests for:

```text
VPS waiting for customer
```

```text
customer waiting for VPS
```

```text
VPS waiting for supplier
```

The summary must correctly identify:

```text
party_waiting
waiting_on
waiting_from
```

Do not derive this merely from sender/recipient.

The business meaning must come from the thread.

---

# 19. IMPORTANT TEST: COMMITMENT VS INTENTION

Test:

```text
"We will submit the quotation by Friday."
```

This should become a commitment.

Test:

```text
"We plan to submit the quotation by Friday."
```

This should NOT automatically become a formal commitment if the production prompt distinguishes intention from commitment.

Follow the exact semantics in the existing production prompt.

---

# 20. IMPORTANT TEST: NO INVENTION

Create a thread that says:

```text
Please send your quotation at the earliest.
```

There is no calendar date.

Expected:

```text
important_deadline = null
```

Do not generate a date.

Similarly, if there is no price:

```text
estimated_value = null
```

Do not estimate.

If there is no owner:

```text
owner remains unchanged/null
```

Do not infer an owner.

---

# 21. SUMMARY QUALITY RULES

The summary should prioritize:

```text
CURRENT STATE
     ↓
BLOCKER / WAITING
     ↓
COMMITMENT / DEADLINE
     ↓
NEXT ACTION
```

It should NOT prioritize:

```text
EMAIL COUNT
EMAIL HISTORY
GREETINGS
SIGNATURES
REPETITIVE CORRESPONDENCE
```

For example, this is poor:

"ABC sent an email on Monday. VPS replied on Tuesday. ABC replied on Wednesday. VPS sent another email on Thursday."

Instead:

"ABC is evaluating VPS's proposal for an automated cleaning system and has requested revised commercial terms. VPS has agreed to provide the revised offer and is currently waiting for confirmation of the required warranty period. The customer is therefore waiting for the revised quotation, which is the next required action."

---

# 22. DO NOT OVER-SUMMARIZE

A short thread should remain short.

The maximum is five sentences, but the model does not need to use five sentences.

Examples:

Information-only:

```text
The customer shared an updated plant shutdown schedule for planning purposes; no action is currently required from VPS.
```

Simple supplier quote:

```text
Supplier ABC has submitted a quotation for the required ultrasonic transducers at the quoted price and delivery schedule. The quotation is awaiting internal commercial review before a purchase decision.
```

Do not force every output into five sentences.

---

# 23. DO NOT DUPLICATE STRUCTURED DATA IN THE SUMMARY

The structured fields exist so the UI can display them separately.

Do not make the paragraph excessively repetitive.

For example, if the UI separately shows:

```text
Owner: Rahul
Due: 15 Oct
Priority: High
```

the summary does not need to mechanically repeat every field unless it is material to understanding the situation.

The summary should explain the business state.

---

# 24. DATABASE / BUSINESS OBJECT INTEGRATION

Inspect how summaries are currently persisted.

If the system already has:

```text
summary
```

continue using it for the human-readable summary.

If structured summary fields already exist, map the new output into them.

If they do not exist, do NOT immediately create a large schema migration unless required by the current implementation.

First determine whether the production structured summary is already intended to be persisted.

If persistence is required and the architecture supports it, prefer adding fields in a controlled migration such as:

```text
current_status
waiting_for
blocker
next_action
risk
important_deadline
commitments
```

But inspect the existing Business Object schema before adding anything.

Do not duplicate fields that already exist elsewhere.

For example, if `due_date` already exists as a first-class business-object field, do not create another competing deadline field without a clear distinction.

---

# 25. IMPORTANT: DISTINGUISH BUSINESS OBJECT STATE FROM AI SUMMARY STATE

Where possible:

```text
Business Object
    status
    owner
    due_date
    priority
```

should remain authoritative system fields.

The AI summarizer can interpret the thread and suggest/derive:

```text
current_status
waiting_for
blocker
next_action
risk
```

but the application should decide which AI-derived values are allowed to update authoritative business-object fields.

Do not allow the summarizer to silently overwrite existing authoritative fields.

---

# 26. LOGGING / OBSERVABILITY

Add sufficient logging to determine:

```text
thread_id
business_object_id
category
summary_family
prompt version/name
LLM model
LLM latency
validation success/failure
retry count
```

Do not log sensitive email content unnecessarily.

The key requirement is that when a summary is wrong, an engineer can determine:

```text
Which category?
Which family prompt?
Which prompt version?
Which model?
Which input?
Did validation pass?
```

This will be critical while tuning Qwen 27B / GPT-OSS 120B.

---

# 27. PROMPT VERSIONING

Because these prompts will evolve frequently, inspect whether the application already supports prompt versions.

If not, at minimum persist/log the prompt filename or prompt identifier used.

For example:

```text
summary_prompt_family = commercial_business
summary_prompt_version = v1
```

Do not hard-code an invisible prompt version.

We will eventually tune prompts against real VPS examples and need reproducibility.

---

# 28. MODEL SETTINGS

Inspect the existing LLM invocation.

For business summarization, favor deterministic behavior.

If the provider supports temperature:

```text
temperature ≈ 0 to 0.2
```

or the repository's existing equivalent.

Do not change global model configuration.

Apply summarization-specific settings only if the current abstraction supports per-call parameters.

Do not change the selected model unless explicitly instructed.

The current system may use GPT-OSS 120B / Qwen-class models, so optimize the prompt and validation architecture rather than assuming a larger model is required.

---

# 29. PERFORMANCE

Do not unnecessarily send massive duplicate context.

Inspect the existing thread representation.

If ExtractionResult already captures facts such as:

```text
organization
deadline
requested_actions
technical_requirements
estimated_value
```

provide those structured facts to the summarizer rather than forcing the model to repeatedly reconstruct them.

However, retain the raw thread as evidence where required for current-state interpretation.

The target is:

```text
structured facts + relevant thread context
```

not:

```text
entire mailbox history
```

---

# 30. FALLBACK BEHAVIOR

If category-specific summarization fails:

1. Do not lose the business object.
2. Do not mark the thread as completed.
3. Preserve existing summary if one exists.
4. Log the summarization failure.
5. Make the failure visible to the application according to existing error handling.
6. Retry according to existing LLM retry policy.
7. Do not silently substitute an unrelated family prompt.

If the repository already has a safe generic summarizer fallback, use it.

---

# 31. BACKWARD COMPATIBILITY

Existing business threads must continue to work.

Do not require reprocessing all historical threads immediately.

The new system should apply when:

* a new thread is created
* a thread receives a new message
* a summary is explicitly regenerated
* a user requests refresh

according to existing application behavior.

If there is a batch/reprocessing mechanism, do not automatically run it unless the existing architecture already supports controlled migration.

---

# 32. UI EXPECTATION

Do not redesign the UI as part of this task unless necessary.

The backend should expose the structured summary in a way that the existing UI can consume.

Conceptually:

```text
Business Thread
────────────────────────────

Summary:
Customer is waiting for VPS to submit...

Status: Quotation Preparation
Waiting: Customer → VPS
Deadline: 15 Oct
Risk: Deadline approaching
Next Action: Finalize and submit quotation

[Timeline]
...
```

The actual UI implementation should follow existing patterns.

---

# 33. IMPLEMENTATION PROCESS

Follow this sequence.

## Step 1 — Inspect

Inspect:

* current summarizer implementation
* prompt loader
* LLM abstraction
* schemas
* business object model
* thread model
* database persistence
* tests
* fixtures
* existing category mapping
* current classifier output
* current extractor output

Do not change anything yet.

## Step 2 — Identify architecture

Document internally:

```text
current summarizer entry point
current prompt loading mechanism
current LLM invocation
current summary schema
current persistence mechanism
current category representation
```

## Step 3 — Implement prompt registry

Create or extend a centralized category → family → prompt mapping.

## Step 4 — Implement prompt composition

Use:

```text
base
+
family
+
production structure
```

according to the existing architecture.

## Step 5 — Pass structured context

Add ClassificationResult / ExtractionResult / Business Object state where not already available.

## Step 6 — Validate structured output

Use the repository's existing validation approach.

## Step 7 — Persist safely

Only update fields that the existing architecture permits.

## Step 8 — Add tests

Test routing, composition, validation, stale information, waiting states, commitments, missing data and representative categories.

## Step 9 — Run existing test suite

Do not stop after new tests pass.

Run the existing relevant test suite and identify regressions.

## Step 10 — Review

Inspect the final diff.

Remove unnecessary changes.

---

# 34. ACCEPTANCE CRITERIA

The implementation is complete only when:

### Prompt routing

Every category has an explicit routing decision.

No category silently falls into an unrelated family.

### Existing prompts

These files are loaded correctly:

```text
summarizer_base_prompt.txt
commercial_buisness.txt
engineering_project.txt
meeting_events.txt
personal_irrelevant_unknown.txt
production_structure_summarizer.txt
service_complaints.txt
```

Their contents are not overwritten.

### Category routing

At minimum:

```text
RFQ                    → commercial_business
INQUIRY                → commercial_business
COMMERCIAL             → commercial_business
CUSTOMER_COMMUNICATION → commercial_business

SERVICE_REQUEST        → service_complaints
COMPLAINT              → service_complaints

ENGINEERING            → engineering_project
PROJECT                → engineering_project

MEETING                → meeting_events
EVENT                  → meeting_events
EXHIBITION             → meeting_events

PERSONAL               → personal_irrelevant_unknown
IRRELEVANT             → personal_irrelevant_unknown
UNKNOWN                → personal_irrelevant_unknown

INFORMATION             → information_internal
PUBLICATIONS            → information_internal
INTERNAL                → information_internal

SUPPLIER_QUOTATION      → supplier_procurement
SUPPLIER_COMMUNICATION  → supplier_procurement
PURCHASE                → supplier_procurement

PURCHASE_ORDER          → purchase_order

INVOICE                 → finance_accounts
FINANCE_ACCOUNTS        → finance_accounts
```

So the complete mapping looks as below

commercial_buisness.txt
    RFQ
    INQUIRY
    COMMERCIAL
    CUSTOMER_COMMUNICATION

service_complaints.txt
    SERVICE_REQUEST
    COMPLAINT

supplier_procurement.txt
    SUPPLIER_QUOTATION
    SUPPLIER_COMMUNICATION
    PURCHASE

purchase_order.txt
    PURCHASE_ORDER

finance_accounts.txt
    INVOICE
    FINANCE_ACCOUNTS

engineering_project.txt
    ENGINEERING
    PROJECT

meeting_events.txt
    MEETING
    EVENT
    EXHIBITION

information_internal.txt
    INFORMATION
    PUBLICATIONS
    INTERNAL

personal_irrelevant_unknown.txt
    PERSONAL
    IRRELEVANT
    UNKNOWN


### Structured output

The LLM output is validated before persistence.

### Evidence discipline

The system does not invent:

* deadlines
* values
* commitments
* owners
* actions
* technical facts

### Current-state behavior

Latest thread information takes precedence over stale history.

### Waiting state

The system can identify:

```text
who is waiting
what they are waiting for
from whom
```

### Next action

The system identifies a supported immediate next action.

### Reliability

LLM failure does not corrupt the Business Object.

### Tests

Routing and representative summarization cases are covered.

### Observability

It is possible to determine which summary family/prompt was used for a generated summary.

---

# 35. FINAL OUTPUT FROM YOU AFTER IMPLEMENTATION

After making the changes, report:

1. Files inspected.
2. Files changed.
3. Category → prompt-family mapping implemented.
4. Categories for which prompt coverage is still missing.
5. Changes to summarizer input/context.
6. Changes to output/schema.
7. Validation added.
8. Tests added/updated.
9. Tests executed and results.
10. Any architectural issues or risks discovered.

Do not claim tests passed unless you actually ran them.

Do not claim all categories are supported unless every category has an explicit production path.

Do not modify unrelated code.
