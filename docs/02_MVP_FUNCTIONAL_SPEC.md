# 02 — MVP Functional Specification

**Module:** VPS Work Control Tower — Email Control Tower (MVP)
**Depends on:** `00_PRODUCT_CHARTER.md`, `01_DOMAIN_MODEL.md`

---

## 1. MVP goal (one sentence)

> Every relevant inbound business email is captured, understood, classified into the right
> category, assigned an owner (or explicitly parked as informational), given a status and a
> next action, and is fully traceable to its source — visible to management without asking
> anyone.

Everything in this document serves that sentence. Anything that does not is out of scope.

---

## 2. Scope boundary

### In (MVP)
- Gmail ingestion + manual entry + file upload.
- One object engine, seven object types.
- AI classification + extraction at Level 1–2, confidence-gated, with Needs Review.
- Ownership, status, priority, next action, due date.
- Business Thread: read + manual enrichment (notes, logged calls, files, tasks).
- Five core screens + thin Masters/Admin.
- Daily digest + critical-only notifications.
- Activity ledger + audit from day one.

### Out (later phases)
- Outbound / automatic email · calendar write-back · WhatsApp / voice · conversational
  "Ask VPS" copilot (stubbed only) · commitment auto-extraction UI (data model only) ·
  supplier-quote comparison intelligence · mobile app · BI dashboards · Knowledge System
  integration.

See `03_ROADMAP.md` for where each lands.

---

## 3. The first vertical slice (build this before anything else)

```
Gmail
  → fetch new mail (server-side)
  → reconstruct thread
  → extract attachments
  → identify sender / recipients → match to organization/contact (suggest)
  → AI classify (RFQ? service? supplier? …) with confidence
  → AI extract (org, contact, intent, deadline, priority, requested actions)
  → create OR update a Business Object
  → land in Triage with suggested owner + suggested due date
  → human accepts / edits / rejects in Triage
  → object appears on Work List, My Work, Control Tower, and its Business Thread
```

**Slice definition of done:** a real RFQ email arriving in the connected mailbox becomes an
`RFQ-2026-xxxxx` object with a suggested owner and due date, visible on Triage and openable
as a Thread, traceable to the original email — with a human able to confirm it in one action.

Only after this loop works end-to-end do you replicate it for service / supplier / meeting /
event / information, and add enrichment.

---

## 4. Screens

The MVP has **five core screens** plus a thin **Masters/Admin**. Every screen must answer:
*what happened · what is happening · what needs to happen next.*

### Screen 1 — Triage / Inbox

**Purpose:** the single place new communications land before they become owned work. This is
the AI-human feedback loop.

**Contents:** a list of newly ingested items awaiting confirmation, each showing:
- AI classification + confidence (e.g. `RFQ · 97%`)
- Matched organization/contact (or "unmatched — create/match")
- Suggested owner + suggested priority + suggested due date
- One-line AI summary and the source (openable original email)

**Interactions per item:**
- **Accept** — confirm classification, owner, due; the object leaves Triage into the work
  queues.
- **Edit** — correct any field (this is training data — see §7).
- **Ignore** — permanently remove this email and its chain from Triage / Work (manual
  `IGNORE` classification; also training data). Same outcome as historical Reject.
- **Reassign** — change suggested owner.
- **Bulk accept** high-confidence items.

**Confidence routing into this screen:**
- `> 95%` → object auto-created; appears in Triage pre-confirmed (light-touch review).
- `80–95%` → object created as **suggested**; needs confirmation.
- `< 80%` → **Needs Review** sub-tab; requires human classification.

**Acceptance criteria:**
- No inbound business email is invisible: it is either an object or in Needs Review.
- Accepting an item is one click for a high-confidence match.
- Every Triage decision is logged as an activity.

---

### Screen 2 — Work List (unified, filterable)

**Purpose:** the one list of all Business Objects, filterable to become any "dashboard"
without building separate pages. This is how the source proposal's seven dashboards collapse
into one screen — cheaper to build, more consistent.

**Default columns:** `ID · Type · Title · Organization · Owner · Priority · Status ·
Next action · Due · At-risk`.

**Saved filter presets (these ARE the dashboards):**
- **Quotations** — classification `RFQ`, `INQUIRY`
- **Service** — `SERVICE_REQUEST`, `COMPLAINT`
- **Suppliers** — `SUPPLIER_QUOTATION`, `SUPPLIER_COMMUNICATION`, `PURCHASE`
- **Customer** — `CUSTOMER_COMMUNICATION`, `COMMERCIAL`
- **Finance / Accounts** — `FINANCE_ACCOUNTS`, `INVOICE`
- **Purchase Orders** — `PURCHASE_ORDER`
- **Project Mgmt** — `PROJECT`, `ENGINEERING`
- **Meetings & Events** — `MEETING`, `EVENT`, `EXHIBITION`
- **Publications** — `PUBLICATIONS`
- **Information** — `INFORMATION`, `INTERNAL`
- **Overdue** — `derived_state = overdue`
- **Unowned** — `owner is null`
- **Waiting (external)** — `status = WAITING_EXTERNAL`
- **At risk** — `is_at_risk = true`

**Interactions:** sort, filter, group-by (owner / status / type), open any row → its Thread,
inline change of owner / status / due (audited).

**Acceptance criteria:**
- Each preset renders the correct subset with correct derived states.
- Value roll-up (sum of `estimated_value`) shown for the Quotations preset.
- Every actionable row shows an owner or is caught by the Unowned preset.

---

### Screen 3 — Business Thread (the object detail)

**Purpose:** the complete record of one object. The most important screen in the system.

**Layout (top to bottom):**
1. **Header** — ID, type, title, organization, owner, status, priority, due. The three
   questions rendered explicitly:
   - *What happened* — one line.
   - *What is happening* — one line.
   - *What needs to happen next* — the `next_action` + its owner + due.
2. **Type-specific panel** — RFQ fields / service fields / etc. (per `01` §4).
3. **AI summary** — running summary, regenerated as the thread grows.
4. **Timeline** — the ordered activities: emails, logged calls, notes, status changes,
   uploads. Each entry shows author, timestamp, source, and (for ingested items) the AI
   interpretation.
5. **Documents** — attached files with type and extracted-text preview.
6. **People** — customer-side + VPS-side.
7. **Tasks** — checklist with assignee, status, due.
8. **AI conversation panel** — see §5.

**Interactions:**
- **Add conversation / note** (free text → AI structures it; original retained).
- **Log a call** (phone/WhatsApp/verbal).
- **Upload document.**
- **Create task**, change owner/status/due/priority — all audited.
- **Open source** — jump to the originating email/document in one click (traceability
  criterion).

**Acceptance criteria:**
- The three questions are always answerable from the header.
- Adding a natural-language note updates structured fields correctly and keeps the verbatim
  original.
- One click reaches the source of any item on the timeline.

---

### Screen 4 — My Work

**Purpose:** the individual view that makes each employee's day easier — the reason people
feed the system.

**Contents:**
```
OVERDUE      n
TODAY        n
THIS WEEK    n
WAITING      n   (things I'm waiting on others for)
NEW          n   (assigned to me, not started)
```
Each item: title, due, one-line next action, quick actions (open thread, mark done, log a
call).

**Acceptance criteria:**
- Shows exactly the objects where the user is owner or next-action owner.
- Overdue and due-today are unmissable.

---

### Screen 5 — Control Tower (management)

**Purpose:** management sees where the business is leaking, without asking employees. This
is the screen that justifies the project to you.

**Contents:**
```
URGENT       overdue · due today · due this week
NEW          new RFQs · service requests · supplier comms
WAITING      waiting on customers · suppliers · internal
MEETINGS     today · this week
UNOWNED      count → click to the Unowned preset
AT RISK      count → click to the At-risk preset
```
Plus a **business pipeline** strip:
```
RFQs:     open · awaiting response · overdue · ₹ pipeline value
Service:  open · critical · overdue
Supplier: pending · overdue
```

**Interactions:** every number is a link into the filtered Work List. Management drills from
a count to the exact items in one click.

**Acceptance criteria:**
- All counts reconcile with the Work List presets.
- Overdue + Unowned are visible on load, top of screen.

---

### Screen 6 — Masters / Admin (thin)

**Purpose:** manage organizations, contacts, users, teams; set classification/routing rules;
configure ingestion; manage **assignable owners**.

**Contents:**
- CRUD for `organization`, `contact`, `user`, `team`; view/merge duplicate orgs (the
  alias/domain write-back from Triage); routing rules (e.g. *cleaning RFQs → Sales
  Engineer A*).
- **Assignable owners:** list seeded from `GMAIL_MAILBOXES` (local-part label) plus
  Admin-added people (name + email). Adding someone in Admin and later to
  `GMAIL_MAILBOXES` (or the reverse) **reuses one assignee row** — no duplicate, no error.
- **Operator labels (manual):** Admin CRUD for *manual categories* (seeded Ignore /
  Dubious; AI taxonomy stays code-defined) and *manual tags* (seeded Follow-up,
  Strategic, Prospect). Tags are multi-valued on objects; shown as Work List chips.
- Gmail ingest settings: which mailboxes (`GMAIL_MAILBOXES` / ingest-config API), pre-AI
  filters.
- **Ingestion health** and acceptance invariants (pulled / pending / classified / linked /
  review / error / ignored) for operators.

**Acceptance criteria:**
- An org can be created/merged and its domains/aliases edited.
- A routing rule changes the suggested owner for matching future items.
- An Admin assignee email that later appears in `GMAIL_MAILBOXES` does not create a second
  owner row or break sync.

---

### Screen 7 (stub only) — Ask VPS

A visible but minimal "Ask VPS" box that, in MVP, runs a small set of **pre-built structured
queries** (overdue RFQs, unowned items, waiting-on-customer) by translating to filters — not
a free-form LLM copilot yet. Full conversational copilot is Phase 4. Include the box so the
UX has a home for it; do not over-build it now.

---

## 5. The AI conversation panel (per object)

Each Business Object has an AI panel that is **more than a comment box**. In MVP it operates
at Level 1–2 (observe + recommend). A user types natural language; the system:

1. Understands the statement.
2. Appends it to the thread as an activity (verbatim retained, author + timestamp).
3. Extracts structured facts and proposes field updates (confidence-scored).
4. Proposes tasks / next actions.
5. Updates the AI summary.
6. **Asks for confirmation before mutating** anything load-bearing.

**Example:**

> **User:** "I spoke to ABC today. They need the quotation by Friday and want automatic
> loading."
>
> **AI:** "Added the call to `RFQ-0267`.
> Updated (pending your confirmation): quotation deadline → Fri 18 Sep; requirement →
> automatic loading.
> Suggested tasks: (1) prepare automatic-loading concept, (2) update quotation scope.
> Add these?"
>
> **User:** "Yes. Automatic loading to Suresh, quotation to me."
>
> → Two tasks created with owners and due dates; activity + audit recorded.

The user never sees the schema. The AI never finalises a field without a human confirm in
the MVP.

---

## 6. Email intelligence (functional behaviour — full spec in `06`)

Functionally, for every ingested email the system must:
- Reconstruct the Gmail thread and extract attachments.
- Identify sender/recipients and match to org/contact (domain → email → fuzzy → create/match).
- Classify into one category with a confidence score, from the taxonomy:
  `RFQ · INQUIRY · SERVICE_REQUEST · SUPPLIER_QUOTATION · SUPPLIER_COMMUNICATION ·
  CUSTOMER_COMMUNICATION · MEETING · EVENT · EXHIBITION · INFORMATION ·
  PUBLICATIONS · INVOICE · FINANCE_ACCOUNTS · COMMERCIAL · PURCHASE · PURCHASE_ORDER ·
  ENGINEERING · PROJECT ·
  COMPLAINT · INTERNAL · PERSONAL/IRRELEVANT · UNKNOWN`.
  Follow-up is a tag on any item, not a classification.
  PUBLICATIONS = industry magazines/newsletters/journals; INFORMATION = other FYI.
  INQUIRY = early commercial interest; RFQ = formal quote / tender request. Both land on Quotations.
  FINANCE_ACCOUNTS = finance/accounts operational matter (AR/AP, payments, tax, banking);
  INVOICE = invoice document exchange without broader accounts execution.
  PURCHASE = pre-PO procurement; PURCHASE_ORDER = actual PO received from customer or issued by VPS.
- Detect **intent** (not just category): e.g. "submit quotation by Monday, revised drawing
  attached" → intent `request_for_quotation`, deadline Monday, attachment drawing, priority
  high.
- Extract deadline, distinguishing **explicit** ("submit by 18 Sep") from **inferred**
  ("customer expects an urgent response"); inferred deadlines are labelled as such.
- Emit a structured JSON extraction (schema in `06`) that the application layer — not the
  LLM — turns into object create/update.
- Route by confidence into auto-create / suggest / Needs Review.

---

## 7. Human-in-the-loop and learning

Every Triage correction is signal:
- Wrong classification corrected → recorded against the email features.
- Repeated owner assignment for a pattern → the routing rule for that pattern strengthens
  (e.g. cleaning RFQs → Sales Engineer A).

MVP keeps this simple: store corrections + let Masters/Admin encode explicit routing rules.
Learned/automatic routing is a later refinement — do not build an ML routing model now.

---

## 8. Notifications (deliberately quiet)

- **Immediate (rare):** critical service request; overdue high-value RFQ; unassigned
  critical work.
- **Daily digest (per user):** "3 overdue · 7 due today · 4 new RFQs · 2 customer responses
  pending."
- **Daily management digest:** pipeline value · overdue · unowned · critical service ·
  waiting register.

The system surfaces **exceptions**, not a stream. Notification fatigue kills adoption.

---

## 9. MVP acceptance criteria (the bar for "done")

Mirror of `00` §5, expressed as tests:

1. Feed 1 week of real mailbox traffic → ≥ 95% of relevant business emails appear in WCT.
2. On a labelled sample → ≥ 90% correct classification.
3. Query the DB → 0 actionable objects that are neither owned nor in the Unowned queue.
4. Query the DB → 0 active objects without a status.
5. Query the DB → 0 active objects without a next action.
6. For any object, the source email/doc/conversation opens in 1 click.
7. As a manager, list all overdue + unowned work without contacting any employee.
8. As an employee, log a call in natural language and see the correct fields update with the
   original text retained.

---

## 10. Deferred features (named, so they are not forgotten)

Outbound reply generation → Phase 5 · calendar write-back → Phase 3 · "why is this stuck?"
and "what did we promise?" copilot answers → Phase 4 · supplier-quote comparison → Phase 4+
· commitment extraction UI → Phase 2 · voice transcription → post-MVP · Knowledge System
push of Information/Documents → after both systems are stable.
