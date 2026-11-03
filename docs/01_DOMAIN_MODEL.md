# 01 — Domain Model

**Stack-agnostic.** Everything here is expressed as entities, fields, and states. It maps
cleanly to Frappe DocTypes *or* to PostgreSQL tables (see `04`/`05` once the fork is
decided). Field types are given generically (text, longtext, date, datetime, enum, decimal,
link, boolean, json).

---

## 1. The core model

Five concepts, in dependency order:

```
SOURCE          →   where a thing came from (Gmail, Calendar, upload, manual)
   ↓
ACTIVITY        →   one dated event (email received, call logged, status changed…)
   ↓
BUSINESS OBJECT →   the tracked unit of work (RFQ, Service Request, …)
   ↓
BUSINESS THREAD →   the full timeline of activities + state around one object
   ↓
ACTIONS         →   tasks, next action, commitments arising from the object
```

The **Business Object** is the master record. A **Source** never becomes the master; it is
always ingested *into* an Activity that is *attached to* a Business Object.

---

## 2. The common Business Object engine

Every object type shares this common core. Type-specific fields (in §4) sit on top; they
never duplicate these.

### `business_object` (common fields)

| Field | Type | Notes |
|-------|------|-------|
| `id` | text | Human-readable, type-prefixed, e.g. `RFQ-2026-00427`, `SRV-2026-00112` |
| `object_type` | enum | `rfq` · `service_request` · `supplier_quote` · `meeting` · `event` · `information` · `task` · `purchase_order` · `purchase` · `finance_accounts` · `engineering` |
| `title` | text | Short human title, AI-suggested, human-editable |
| `description` | longtext | Free-form summary of what this object is |
| `organization_id` | link → `organization` | The customer/supplier/other party |
| `primary_contact_id` | link → `contact` | Main person on the other side |
| `owner_id` | link → `assignee` | **Single accountable person** (mailbox or Admin-managed owner — not login `user`). Nullable → Unowned queue |
| `team_id` | link → `team` | Supporting team |
| `priority` | enum | `low` · `medium` · `high` · `critical` |
| `status` | enum | Universal status (see §5) |
| `type_status` | text | Optional object-specific sub-status overlaid on universal status |
| `next_action` | text | One line: what must happen next |
| `next_action_owner_id` | link → `user` | May differ from object owner (login user; optional) |
| `due_at` | datetime | The operative deadline |
| `due_is_inferred` | boolean | True if AI inferred the deadline vs. it being explicit |
| `created_at` | datetime | |
| `updated_at` | datetime | |
| `completed_at` | datetime | |
| `source_type` | enum | `gmail` · `calendar` · `upload` · `manual` |
| `source_ref` | text | ID of originating email / event / file / entry |
| `ai_summary` | longtext | AI-maintained running summary of the thread |
| `ai_confidence` | decimal | Confidence in the object's classification (0–1) |
| `is_at_risk` | boolean | Derived flag (see §9) |
| `estimated_value` | decimal | Optional commercial value (RFQ/quote), for pipeline views |
| `currency` | text | Default INR |

### Relationships available to every object

- `related_objects` — object ↔ object links (e.g. a Meeting related to an RFQ).
- `activities` — the thread (§7).
- `tasks` — child tasks (§4.7).
- `documents` — attached files (§8).
- `people` — everyone involved (customer-side + VPS-side).
- `comments` — human comments / AI conversation entries.

> **Design rule:** do not create a separate database universe per object type. There is one
> `business_object` engine; type-specific detail lives in a small companion record
> (`rfq_details`, `service_details`, etc.) or as extra fields on the same object in Frappe.
> This is what keeps the system coherent instead of a pile of mini-apps.

---

## 3. Object type catalogue

### MVP object types (engine catalogue)

1. RFQ / Quotation Opportunity
2. Service Request
3. Supplier Quote
4. Meeting
5. Event / Invitation
6. Information
7. Task
8. Purchase Order
9. Purchase (pre-PO procurement)
10. Finance / Accounts (invoice + finance + commercial)
11. Engineering / Project

### Post-MVP object types (roadmap only — do not build now)

Sales Order · Complaint (as richer type) · Tender ·
Exhibition (as a richer object) · Vendor development · Internal
decision · Approval · Contract · CAPEX opportunity.

---

## 4. Type-specific fields

Only the fields **beyond** the common core are listed.

### 4.1 RFQ / Quotation (`rfq`)
| Field | Type | Notes |
|-------|------|-------|
| `product_requested` | text | e.g. "Automated parts cleaning system" |
| `technical_requirements` | longtext | Consolidated requirements captured over the thread |
| `quotation_deadline` | datetime | When the customer expects the quote |
| `quotation_value` | decimal | Quoted amount once prepared |
| `quotation_sent_at` | datetime | |
| `win_status` | enum | `open` · `won` · `lost` · `no_bid` |
| `missing_information` | json | List of what is still needed to quote (AI + human) |

### 4.2 Service Request (`service_request`)
| Field | Type | Notes |
|-------|------|-------|
| `machine` | text | Machine / model |
| `serial_number` | text | |
| `problem_description` | longtext | |
| `reported_at` | datetime | |
| `engineer_id` | link → `user` | Assigned technician |
| `promised_response_at` | datetime | |
| `promised_resolution_at` | datetime | |
| `parts_required` | json | |
| `site_visit_required` | boolean | |
| `resolution_notes` | longtext | |

### 4.3 Supplier Quote (`supplier_quote`)
| Field | Type | Notes |
|-------|------|-------|
| `item_or_service` | text | What was quoted for |
| `for_object_id` | link → `business_object` | The RFQ/purchase this feeds |
| `quoted_price` | decimal | |
| `lead_time_days` | integer | |
| `validity_until` | date | |
| `payment_terms` | text | |
| `technical_deviations` | longtext | |
| `previous_price` | decimal | For comparison intelligence later |
| `review_state` | enum | `pending` · `technical_review` · `commercial_review` · `accepted` · `rejected` |

### 4.4 Meeting (`meeting`)
| Field | Type | Notes |
|-------|------|-------|
| `scheduled_at` | datetime | |
| `duration_minutes` | integer | |
| `location_or_link` | text | Physical or video link |
| `purpose` | text | |
| `agenda` | longtext | |
| `calendar_event_ref` | text | Google Calendar event id (Phase 3) |
| `participants` | json | People + roles |
| `minutes` | longtext | Post-meeting notes |
| `decisions` | json | |
| `for_object_id` | link → `business_object` | Related RFQ / service / etc. |

### 4.5 Event / Invitation (`event`)
| Field | Type | Notes |
|-------|------|-------|
| `event_kind` | enum | `exhibition` · `conference` · `customer_visit` · `supplier_visit` · `webinar` · `industry_event` · `other` |
| `starts_at` / `ends_at` | datetime | |
| `venue` | text | |
| `attending_users` | json | Who from VPS is going |
| `expected_leads` | json | Leads/RFQs to arise (matures into linked objects later) |
| `follow_up_required` | boolean | |

### 4.6 Information (`information`)
| Field | Type | Notes |
|-------|------|-------|
| `topic` | text | |
| `info_type` | enum | `standard` · `catalogue` · `specification` · `technical_paper` · `announcement` · `other` |
| `tags` | json | |
| `knowledge_candidate` | boolean | Flagged for future push to Knowledge System |

> Information objects are **not** tasks. They exist so that non-actionable-but-important mail
> (a standard, a catalogue, a spec) is captured and findable without polluting the work
> queues. This is the natural feed into the Knowledge System later.

### 4.7 Task (`task`)
| Field | Type | Notes |
|-------|------|-------|
| `parent_object_id` | link → `business_object` | The object this task serves (nullable for standalone tasks) |
| `assignee_id` | link → `user` | |
| `task_status` | enum | `open` · `in_progress` · `blocked` · `done` · `cancelled` |
| `blocked_reason` | text | |
| `dependency_task_ids` | json | Optional task-to-task dependencies |

---

## 5. Universal status model

One status ladder underlies every object. Object-specific sub-statuses (`type_status`) sit
on top of it but never replace it — this keeps cross-object dashboards possible.

```
NEW                →  entered the company, not yet triaged
TRIAGE             →  under classification / owner assignment
ASSIGNED           →  has an owner, work not yet started
IN_PROGRESS        →  work underway
WAITING_INTERNAL   →  blocked on someone inside VPS
WAITING_EXTERNAL   →  blocked on customer / supplier
READY_FOR_REVIEW   →  work done, awaiting internal review
READY_TO_SEND      →  approved, awaiting outbound action
COMPLETED          →  done
CANCELLED          →  dropped / not pursued
```

### The four states management actually cares about (derived, highly visible)

These are computed from the ladder above and shown prominently everywhere:

- **New** — something entered; not yet owned/triaged.
- **Needs Attention** — someone at VPS must act (`ASSIGNED`, `IN_PROGRESS`,
  `WAITING_INTERNAL`, `READY_FOR_REVIEW`, `READY_TO_SEND`).
- **Waiting** — VPS has done its part; waiting on an external party (`WAITING_EXTERNAL`).
- **Overdue** — `due_at` has passed and status is not `COMPLETED`/`CANCELLED`.

---

## 6. Ownership model

- **Owner** — exactly one accountable person per actionable object. Non-negotiable.
  In implementation this is an **`assignee`** (scraped mailbox identity or Admin-managed
  person), distinct from `app_user` (who can log into WCT). See `05` §7b.
- **Supporting team** — the team backing the owner.
- **Contributors** — others doing work on it.
- **Approver** — required for `READY_FOR_REVIEW` → `READY_TO_SEND` transitions (used more in
  later phases).
- **Observer** — visibility without responsibility (e.g. management watching a big RFQ).

**The Unowned queue** is a first-class, always-visible view: every actionable object with a
null `owner_id`. Reducing this to zero is a daily management ritual and is arguably the
single biggest operational win in the whole system.

---

## 7. Activity ledger and Business Thread

### `activity` (the thread is the ordered set of activities on an object)

| Field | Type | Notes |
|-------|------|-------|
| `id` | text | |
| `object_id` | link → `business_object` | |
| `timestamp` | datetime | |
| `user_id` | link → `user` | Who created it (system user for ingested items) |
| `activity_type` | enum | see below |
| `source_type` | enum | `gmail` · `calendar` · `upload` · `manual` · `system` |
| `source_ref` | text | |
| `description` | longtext | Human-readable event text |
| `ai_interpretation` | json | Structured extraction the AI derived from this activity |
| `changes` | json | For state changes: field, old value, new value |
| `attachments` | json | Linked document ids |

**Activity types:**
```
EMAIL_RECEIVED · EMAIL_SENT · PHONE_CALL · MEETING · VERBAL_CONVERSATION · NOTE
DOCUMENT_UPLOADED · STATUS_CHANGE · OWNER_CHANGE · PRIORITY_CHANGE · DUE_CHANGE
TASK_CREATED · TASK_COMPLETED · COMMENT · AI_ACTION
```

### The Business Thread

The thread is not a data structure of its own — it is the **rendered view** of one object:
its common fields + type fields + ordered activities + documents + people + tasks +
comments + AI panel. It answers, in one place: *what happened, what is happening, what needs
to happen next.* See `02_MVP_FUNCTIONAL_SPEC.md` §Screen 3 for the exact layout.

### Email chain identity (ingestion)

Inbound Gmail copies of the same delivery across mailboxes share an RFC 5322 `Message-ID`.
That is the canonical message key (`rfc_message_id`). Reply chains use `References` /
`In-Reply-To` to form `rfc_thread_key`. Gmail API `id` / `threadId` are mailbox-local and
only map a mailbox sighting onto the canonical email + thread. Concurrent multi-mailbox
ingest must treat uniqueness conflicts as sightings. Plain body text is preferred; when an
email is HTML-only, derive `body_text` from HTML for classification and UI. See `05` §7 and
`06` §2.

### Manual enrichment (critical for MVP)

Phone calls and verbal conversations are captured by the user in natural language — **do not
try to solve voice AI first.** An "Add conversation / note" action lets a user type:

> "Spoke to Mr Rao today. Line runs 16 hrs/day, max component 450×300×200 mm, wants the
> quote by Friday."

The AI then: appends a `VERBAL_CONVERSATION` activity, extracts structured facts
(`technical_requirements`, `quotation_deadline`), proposes tasks, updates `ai_summary`, and
**retains the original text verbatim** with author + timestamp. The user never needs to know
the schema.

---

## 8. Documents

Attachments are first-class, not blobs hidden in emails.

### `document`
| Field | Type | Notes |
|-------|------|-------|
| `id` | text | |
| `object_id` | link → `business_object` | |
| `filename` | text | |
| `content_hash` | text | Dedupe identical files |
| `mime_type` | text | |
| `storage_ref` | text | Object-storage key |
| `extracted_text` | longtext | OCR / text extraction (async) |
| `doc_classification` | text | e.g. RFQ, drawing, spec, prior quotation |
| `entities` | json | Extracted entities |
| `knowledge_candidate` | boolean | For future Knowledge System push |

Pipeline: `upload/email attachment → hash → metadata → text/OCR extraction → classification
→ entity extraction → attach to object`.

---

## 9. Derived / computed intelligence (foundation for management views)

These are computed, not entered:

- **`is_at_risk`** — true when any of: overdue; no activity for N days on an active object;
  `WAITING_EXTERNAL` beyond a threshold; high-value RFQ approaching deadline with missing
  information.
- **Waiting register** — all objects in `WAITING_EXTERNAL` / `WAITING_INTERNAL`, grouped by
  what is being waited on.
- **Commitments** — extracted from communications: statements like "we will send the
  quotation tomorrow" (VPS commitment) or "customer will send the drawing by Friday"
  (customer commitment). Stored as structured commitment records:
  `{ party, text, due, status, source_activity_id }`. This powers the *"What did we
  promise?"* and *"What did the customer promise?"* views. (Extraction built in Phase 2; the
  data model exists from the start.)

---

## 10. Entity masters and resolution

The hardest and most valuable early problem is matching every communication to the right
company and person. The same customer appears as "ABC Engineering Pvt Ltd", "ABC Engg",
`abcengineering@gmail.com`, "Mr Rao", "Rao Industries". Get this wrong and the whole system
feels unreliable.

### `organization`
| Field | Type | Notes |
|-------|------|-------|
| `id` | text | |
| `org_type` | enum | `customer` · `supplier` · `both` · `other` |
| `legal_name` | text | |
| `aliases` | json | Known alternate names |
| `email_domains` | json | e.g. `["abcengg.com"]` — strong match signal |
| `contacts` | json | Linked contact ids |
| `industry` | text | |
| `location` | text | |

### `contact`
| Field | Type | Notes |
|-------|------|-------|
| `id` | text | |
| `organization_id` | link → `organization` | |
| `full_name` | text | |
| `email_addresses` | json | |
| `phone_numbers` | json | |
| `role` | text | |

### `user`, `team`
Internal VPS people and teams (map to Frappe users/roles if on Frappe).

### Entity resolution for MVP — deliberately pragmatic

1. **Domain match first** — sender email domain against `organization.email_domains`. Highest
   confidence.
2. **Exact email match** — against `contact.email_addresses`.
3. **Fuzzy name match** — against `legal_name` + `aliases`, surfaced as a *suggestion*.
4. **No match** → present a **"Match to existing org / Create new"** step in Triage. Human
   confirms; the confirmed alias/domain is written back so the system learns.

Do **not** build automated entity clustering or a resolution ML model for the MVP. The
suggest-and-confirm loop is enough and it trains the masters organically.

---

## 11. AI-derived fields carry provenance and confidence

Any field the AI populated records: the value, a confidence score, the source activity it
was derived from, and whether a human has confirmed it. This makes the confidence gating
(`00` §3.6), the Needs Review queue, and the audit trail all work from the same substrate.

### `ai_extraction`
| Field | Type | Notes |
|-------|------|-------|
| `id` | text | |
| `object_id` | link → `business_object` | |
| `activity_id` | link → `activity` | Source |
| `field` | text | Which field this populates |
| `value` | json | |
| `confidence` | decimal | 0–1 |
| `confirmed_by` | link → `user` | Null until a human confirms |
| `model_ref` | text | Which model/version produced it (provider-swappable) |

---

## 12. Audit history

Every change to a load-bearing field (`owner_id`, `status`, `due_at`, `priority`,
`organization_id`, `quotation_value`, assignment) records who, when, old value, new value,
and — where available — why. On Frappe this is largely native; on Postgres it is an
append-only `audit_log` table. Traceability is a product feature, not an afterthought.

---

## 13. Entity-relationship summary

```
organization 1──* contact
organization 1──* business_object
contact       1──* business_object (primary_contact)
user          1──* business_object (owner)
team          1──* business_object

business_object 1──* activity
business_object 1──* task
business_object 1──* document
business_object 1──* ai_extraction
business_object *──* business_object  (related_objects)

business_object 1──* commitment   (Phase 2 data, model from start)
activity        1──1 source        (gmail / calendar / upload / manual)
```

This is the spine. Screens (`02`), the schema (`05`), and the ingestion/AI spec (`06`) all
resolve against these entities.
