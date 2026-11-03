# 10 — Phase 2: Business Threads (Functional & Build Spec)

> **Superseded for current build by `13_PHASE2_BUSINESS_THREAD_SPECS.md`.** This file
> remains the original slice plan (Slices 12–18). Where it still says “seven object
> types”, or that `ENGINEERING` becomes `information`, follow doc 13: the engine already
> has `engineering`, `purchase`, `purchase_order`, and `finance_accounts`, and the
> classifier label lives in `primary_category` (not `category_bucket`).

Phase 1 is live: emails are ingested, classified, summarised (category-aware), owned via
**assignees**, statused, and tagged for follow-up. The system gives **visibility**. Phase 2
turns visibility into **worked cases** — an owner can run an RFQ or a service request to
completion inside WCT without going back to their inbox.

**Depends on:** `00`–`09` (especially `08` classification, `09` summary families, and shipped
MVP slices in `07`). **Continues Cursor slices from** `07` (which ended at Slice 11) as
**Slices 12–18**.

**Out of scope for this rewrite / Phase 2:** remapping additional classifier categories to
new `object_type` values (a later product review). Keep the existing seven types.

---

## 1. Starting state (Phase 1 as actually shipped)

Written against what exists in the codebase and docs today — not earlier draft assumptions.

### 1.1 Taxonomy layers (do not conflate)

Three layers; each has one job:

| Layer | What it is | Where it lives |
|-------|------------|----------------|
| **Classifier label** | Fine-grained `primary_category` (RFQ, SERVICE_REQUEST, ENGINEERING, …) | Activity `ai_interpretation` / AI contracts (`08`) |
| **Summary family** | Prompt family for category-aware thread summaries | Runtime map in `09` / `summary_families.py` (already live on classify) |
| **Object type** | One of seven engine types | `business_object.object_type` via `CATEGORY_TO_OBJECT_TYPE` (`06`, `ai_contracts.py`) |

Summary-family ids such as `commercial_business` or `engineering_project` are **not**
classifier outputs and are **not** new object types. Optional Phase 2 denormalization of
`primary_category` / `summary_family` onto `business_object` is for query convenience only
(§9) — it does not invent a second classifier.

### 1.2 Label → object-type mapping (current, unchanged in Phase 2)

| Labels | Object type |
|--------|-------------|
| RFQ · INQUIRY | `rfq` |
| SERVICE_REQUEST · COMPLAINT | `service_request` |
| SUPPLIER_QUOTATION | `supplier_quote` |
| MEETING | `meeting` |
| EVENT · EXHIBITION | `event` |
| SUPPLIER_COMMUNICATION · CUSTOMER_COMMUNICATION · INFORMATION · PUBLICATIONS · INTERNAL | `information` |
| INVOICE · FINANCE_ACCOUNTS · COMMERCIAL | `finance_accounts` |
| PURCHASE | `purchase` |
| PURCHASE_ORDER | `purchase_order` |
| ENGINEERING · PROJECT | `engineering` |
| PERSONAL · IRRELEVANT | ignored — never an object (AI may emit) |
| IGNORE | ignored — never an object (**manual only**) |
| DUBIOUS | information — parks uncertain mail (**manual only**; Work List Dubious tab) |
| UNKNOWN | no auto object (triage / review path) |

Work List tabs filter by **classifier label**, not by inventing per-tab object types.
`ENGINEERING` / `PROJECT` already become `information` objects with the
`engineering_project` **summary family**. Phase 2 does **not** add an eighth object type.

### 1.3 Identity model (owners)

| Concept | Points at | Notes |
|---------|-----------|-------|
| Object `owner_id` | `assignee` | Mailbox-seeded or Admin-managed; not login user |
| `next_action_owner_id` | `app_user` | Login user |
| Task `assignee_id` | `app_user` | Login user |
| Phase 2 `follow_up_owner_id` | `app_user` | Default: email-match object `assignee` → `app_user`, else current user / null |

My Work “objects I own” must resolve the logged-in `app_user` to matching `assignee`(s) by
email (and next-action ownership), not compare `app_user.id` to `owner_id` directly.

### 1.4 Already in place vs Phase 2 depth

| Area | Phase 1 today | Phase 2 owns |
|------|---------------|--------------|
| Enrichment | `POST …/enrich` + Thread note UI (verbal; often auto-confirm) | Confirm UX; note / call / upload; apply enrichment commitments; category-aware re-summarize after apply |
| Tasks | `task_details` + create-from-enrichment | Thread task lifecycle; My Work assigned tasks; promote → next_action |
| Follow-up | Boolean/tag on activities + quotation silence job | Dated/ownable columns; My Work; promote → next_action or convert → task |
| Waiting | `waiting_internal` / `waiting_external` statuses | `waiting_since`; Waiting Register; at-risk thresholds |
| Commitments | Table + summary JSON display; `extract_commitments` stub | Suggest → confirm; Thread panel; two cross-object views; overdue → at-risk / digest |
| Audit | `audit_log` writes via object engine | History UI on Thread |
| Category-aware summary | Live on classify/apply path (`09`) | Wire into enrichment re-summarize |
| Assignees | Admin + `GMAIL_MAILBOXES` sync | Identity rules above for My Work / follow-up defaults |

---

## 2. Phase 2 goal & scope

**Goal (one sentence):**
> An employee can run an entire RFQ, service case, or supplier thread end-to-end inside WCT —
> logging calls, adding files, creating tasks, tracking what each side owes and what's being
> waited on — without leaving for email.

### In scope
1. **Enrichment depth** — harden the shipped AI conversation panel (confirm-apply, kinds,
   uploads, commitments from enrichment, category-aware summary regen).
2. **Tasks & next-action management** — full task lifecycle on threads, surfaced in My Work.
3. **Follow-ups graduated** — Phase 1 tag becomes a scheduled, ownable thing (columns on BO)
   that can set the next action or spawn a task; quotation silence job remains.
4. **Waiting register** — internal/external waiting states, with *how long*, as a bottleneck view.
5. **Commitments** — "what did we promise?" / "what did the customer promise?", extracted and tracked.
6. **Audit trail surfaced in the UI.**

### Out of scope (do not build in Phase 2)
New `object_type` values (including `engineering_project` as a type) · remapping other
categories to dedicated types · conversational "Ask VPS" / "why is this stuck?" (Phase 4) ·
supplier-quote comparison intelligence · outbound/drafted replies (Phase 5) · calendar
write-back & meeting prep (Phase 3) · voice transcription · Knowledge System push ·
re-implementing Slice 8 enrichment from scratch.

### 2.3 Decision: no eighth object type
`engineering_project` remains a **summary family** (`09`) for ENGINEERING/PROJECT labels that
map to `information`. Linking an information object to a parent RFQ/service (when needed) can
use existing related-object / activity patterns; do **not** add `engineering_project_details`
or `ALTER TYPE object_type ADD VALUE 'engineering_project'` in Phase 2.

---

## 3. Feature 1 — Enrichment depth (AI conversation panel)

Builds on Slice 8 / `06` §7.3 / existing `/api/objects/{id}/enrich` — **not** a greenfield rebuild.

**On the Thread, three actions:** *Add note* · *Log a call* (phone / WhatsApp / verbal) ·
*Upload document*.

**Flow:**
1. User types naturally ("Spoke to Mr Rao — line runs 16 hrs/day, max part 450×300×200, wants
   the quote Friday").
2. `AIService.parse_enrichment` returns the `EnrichmentResult` (activity summary, field updates
   with confidence, suggested tasks, commitments).
3. Application **appends the activity immediately** with `original_text` verbatim + author +
   timestamp (nothing lossy, even before confirmation).
4. Proposed field updates / tasks / commitments are shown **for confirmation** — applied only
   on confirm, each write audited. (Fix Phase 1 auto-confirm / “confirm with empty list” UX.)
5. On confirm, regenerate `ai_summary` **category-aware** using the object’s
   `primary_category` → summary family (`09`).

**Rules:** original text is never overwritten by the parse; the AI never finalises a
load-bearing field without a human confirm; uploads run the attachment pipeline (`06` §9) and
land on the thread; enrichment `commitments[]` write suggested `commitment` rows only on
confirm (same gating as §7).

**Acceptance:** a natural-language call log appends a `verbal_conversation` (or note) activity
with the original text, proposes correct field updates/tasks/commitments, applies them only on
confirm, and refreshes the category-aware summary.

---

## 4. Feature 2 — Tasks & next-action management

Tasks already exist in the schema (`task_details`, and standalone tasks are `business_object`
rows). Phase 2 makes them usable on threads and in My Work.

- **On the Thread:** a task checklist — create/edit/complete, with `assignee` (`app_user`),
  `due`, `task_status` (open/in_progress/blocked/done/cancelled), `blocked_reason`.
- **Next action:** `business_object.next_action` + `next_action_owner_id` + `due_at` are
  first-class and editable; a task can be promoted to "the next action".
- **My Work:** tasks assigned to the logged-in user appear alongside objects they own
  (via assignee email match) or for which they are `next_action_owner`; completing a task on a
  thread reflects in My Work and Control Tower counts.
- Every task create/complete writes a `task_created` / `task_completed` activity + audit.

**Acceptance:** an owner can create tasks with assignees and due dates on a thread, mark them
done, and see them in My Work; a blocked task carries a reason and shows in the waiting logic (§6).

---

## 5. Feature 3 — Follow-ups (graduate the Phase 1 flag)

Today a follow-up is a **tag/flag** (classifier `is_follow_up`, manual toggle, quotation silence
job). Phase 2 makes it a scheduled, ownable thing **without** turning it into a `commitment`.

- Columns on `business_object`: `follow_up_at`, `follow_up_note`, `follow_up_owner_id`
  (`app_user`; default via §1.3).
- Setting the Phase 1 tag / quotation silence job **may** populate or refresh these fields
  (product rules in apply layer); clearing the tag clears or leaves dated follow-ups per
  explicit UX (default: clear scheduled follow-up when user clears the flag).
- A due/overdue follow-up surfaces in **My Work** and feeds **at-risk** logic.
- A user can **promote** a follow-up to the object's `next_action` (+ due), or **convert** it
  into a task — one click, no re-typing. Never auto-create a `commitment` from a follow-up.
- Setting/clearing a follow-up is audited.

**Acceptance:** an item with a dated follow-up appears in My Work at the right time, can be
promoted to next-action or a task, and never silently disappears.

---

## 6. Feature 4 — Waiting register

The bottleneck view. Uses existing `waiting_internal` / `waiting_external` statuses plus
`waiting_since` (§9) so you can see *how long*.

- **Screen: Waiting Register** — all objects in a waiting state, grouped:
  ```
  WAITING EXTERNAL     customer drawings · customer info · supplier quotes · commercial approval
  WAITING INTERNAL     engineering · pricing · management approval · purchase
  ```
  Each row: object, who/what it's waiting on, **days waiting**, owner (assignee label), last activity.
- `waiting_since` is set when status enters a waiting state, cleared when it leaves
  (object-engine status change).
- "Waiting too long" (beyond a per-direction threshold) sets `is_at_risk` (extends `05` §10).
- Reachable from Control Tower's existing Waiting counts (drill-through).

**Acceptance:** every waiting object appears with an accurate days-waiting figure; crossing the
threshold flags at-risk; counts reconcile with the Control Tower.

---

## 7. Feature 5 — Commitments

The `commitment` table already exists (`05` §5). Phase 2 fills and surfaces it.

- **Extraction:** `AIService.extract_commitments(thread)` (contract in §10) scans emails and
  enrichment for promises — producing `{party, text, due, status, source_activity}`.
- **Confirmation:** extracted commitments are **suggested**, confirmed by a human before they
  count (same gating discipline). Enrichment confirm (§3) is one entry path; thread-level
  extract is another — both write the same table.
- **On the Thread:** a Commitments panel backed by the `commitment` table (not only summary
  JSON) — VPS-side and other-side, with due and status (open/met/missed/cancelled).
- **Two cross-object views:**
  - *What did we promise?* — `party = vps`, open/overdue, by customer/owner.
  - *What did they promise?* — `party in (customer, supplier)`, open/overdue.
- Overdue VPS commitments feed at-risk and the management digest.

**Acceptance:** confirmed commitments show on the thread and in both cross-object views with
correct party, due, and status; an overdue VPS commitment is visible to management without
asking anyone.

---

## 8. Feature 6 — Audit trail in the UI

The `audit_log` is populated from MVP; Phase 2 exposes it.

- **On the Thread:** a *History* view — owner/status/priority/due/assignment changes with who,
  when, old→new, and reason where present.
- Filterable by field; every Phase 2 mutation (enrichment apply, task, follow-up, commitment,
  waiting transition) writes audit rows.

**Acceptance:** every load-bearing change on an object is inspectable in the UI with who/when/
old→new.

---

## 9. Schema deltas (vs `05`)

Additive only. No new object types.

```sql
-- Optional denormalization for Work List / filters (populated from classify/apply; not a classifier)
ALTER TABLE business_object
  ADD COLUMN primary_category text,   -- mirrors classifier label when known
  ADD COLUMN summary_family   text;   -- from docs/09 SUMMARY_FAMILY_MAP
CREATE INDEX idx_bo_primary_category ON business_object(primary_category);

-- Waiting register: how long has it been waiting
ALTER TABLE business_object
  ADD COLUMN waiting_since timestamptz;   -- set on entering a waiting state, cleared on exit

-- Follow-ups graduated from a flag to a scheduled, ownable reminder (not a commitment)
ALTER TABLE business_object
  ADD COLUMN follow_up_at       timestamptz,
  ADD COLUMN follow_up_note     text,
  ADD COLUMN follow_up_owner_id uuid REFERENCES app_user(id) ON DELETE SET NULL;
CREATE INDEX idx_bo_follow_up ON business_object(follow_up_at)
  WHERE follow_up_at IS NOT NULL;
```

Everything else Phase 2 needs — `activity`, `task_details`, `commitment`, `ai_extraction`,
`audit_log`, `assignee` — already exists. **Do not** add `engineering_project` to
`object_type` or create `engineering_project_details`.

**At-risk extension (`05` §10):** add — `waiting_since` older than a per-direction threshold
(internal and external); overdue `follow_up_at`; overdue open VPS `commitment`.

---

## 10. AI contracts (extends `06`)

`parse_enrichment` — already specified in `06` §7.3; Phase 2 wires confirm-apply +
commitments + category-aware summary regen (§3).

`extract_commitments` — implement the Protocol stub; returns:

```json
{
  "commitments": [
    {"party": "vps",      "text": "Send quotation",       "due": "2026-09-18", "source_span": "we'll send the quote Friday"},
    {"party": "customer", "text": "Send revised drawing", "due": "2026-09-16", "source_span": "drawing by Wednesday"}
  ]
}
```

Rules (unchanged discipline): structured output only; parse-or-fail; each commitment
suggested, not auto-applied; `model_ref` recorded; the LLM never writes the DB. Summarisation
remains **category-aware** via `09` (family from `primary_category`).

---

## 11. Screen changes

- **Business Thread:** deepen enrichment (note / call / upload + confirm); Tasks panel;
  Commitments panel (table-backed); Follow-up control (date/note/owner + promote/convert);
  History view.
- **My Work:** assigned tasks and due follow-ups alongside owned objects (identity rules §1.3).
- **New — Waiting Register** screen (§6).
- **Control Tower / Work List:** Waiting counts drill to the register; *What did we promise
  (overdue)* and *At-risk* inclusive of waiting / follow-up / commitment triggers; presets may
  filter by denormalized `primary_category` / existing label derivation.

---

## 12. Cursor build slices (continue from `07`)

```
Slice 12  Schema deltas & migration        (§9: optional category cols, waiting_since, follow-up cols)
Slice 13  Enrichment depth                 (confirm UX; note/call/upload; commitments on confirm; family re-summary)
Slice 14  Tasks & next-action on threads   (task lifecycle; My Work + assignee↔user identity)
Slice 15  Follow-ups graduated             (columns; promote/convert; My Work + at-risk; keep tag/quotation job)
Slice 16  Waiting register                 (waiting_since; register screen; at-risk thresholds; CT drill-through)
Slice 17  Commitments                      (extract_commitments; confirm; panel; two views; digest/at-risk)
Slice 18  Audit-in-UI + Phase-2 hardening  (History view; run acceptance §13)
```

**Paste-ready prompts** (each: build only this slice; keep the LLM-never-writes-DB boundary;
audit every mutation; one common object engine; seven object types only):

- **12:** "Apply the schema deltas in /docs/10 §9 as one Alembic migration: optional
  primary_category + summary_family on business_object (+ index), waiting_since, follow_up_at /
  follow_up_note / follow_up_owner_id → app_user (+ partial index). Update SQLAlchemy models.
  Do **not** add engineering_project to object_type. No behaviour change yet."
- **13:** "Per /docs/10 §3 and /docs/06 §7.3, deepen Thread enrichment (Slice 8 already exists):
  separate add-note / log-call / upload; stop auto-confirm; show proposed field updates /
  tasks / commitments for confirmation; apply only on confirm (including commitment rows),
  audited; regenerate ai_summary category-aware per /docs/09."
- **14:** "Per /docs/10 §4, implement the task lifecycle on the Thread (create/edit/complete,
  app_user assignee, due, status, blocked_reason) writing task_created/task_completed + audit,
  surface assigned tasks in My Work, and promote a task to next_action. Fix My Work object
  ownership to resolve app_user → assignee by email (§1.3)."
- **15:** "Per /docs/10 §5, graduate follow-ups: follow_up_at/note/owner (app_user), surface
  due/overdue in My Work and at-risk, one-click promote-to-next-action and convert-to-task.
  Keep Phase 1 follow-up tag + quotation silence job; define how they set/clear the columns.
  Audit set/clear. Do not auto-create commitments."
- **16:** "Per /docs/10 §6, set/clear waiting_since on waiting-state transitions and build the
  Waiting Register screen grouped by internal/external with days-waiting, owner, last activity.
  Extend the at-risk job for waiting-too-long. Wire Control Tower drill-through."
- **17:** "Per /docs/10 §7 and §10, implement AIService.extract_commitments, a table-backed
  Commitments panel on the Thread (suggest → confirm), and two cross-object views: What did we
  promise and What did they promise. Overdue VPS commitments feed at-risk and the management
  digest."
- **18:** "Per /docs/10 §8, add the History view exposing audit_log per object
  (who/when/old→new/reason, filterable by field). Then run the Phase-2 acceptance checks in
  /docs/10 §13."

---

## 13. Phase 2 acceptance criteria (the bar for "done")

1. A call logged in natural language appends a verbatim activity and applies correct field
   updates/tasks/commitments **only on confirm**; summary regenerates category-aware.
2. An owner can create, assign, and complete tasks on a thread; they appear in My Work and
   reconcile with Control Tower counts; My Work ownership uses assignee email match.
3. A follow-up with a date surfaces in My Work at the right time and can be promoted to
   next-action or a task (without creating a commitment).
4. The Waiting Register lists every waiting object with an accurate days-waiting figure;
   crossing the threshold flags at-risk.
5. Confirmed commitments appear on the thread and in both cross-object views with correct
   party/due/status; an overdue VPS commitment is visible to management unprompted.
6. Every load-bearing change is inspectable in the History view.
7. **End-to-end test:** pick one live RFQ and one live service case and run each to completion
   entirely inside WCT — no inbox — logging calls, attaching files, creating tasks, tracking
   waiting and commitments.

Criterion 7 is the real exit metric: when it holds for a real case, Phase 2 is done and the
system is a place work *happens*, not just a place work is *seen*.

---

## 14. What comes after

Phase 3 (Calendar + Meetings) is the natural next step — meeting/event labels already map to
`meeting` / `event` objects; Phase 3 links them to Google Calendar and adds meeting prep and
post-meeting capture. Phase 4 (Ask VPS copilot, "why is this stuck?") then sits on top of the
rich thread data Phase 2 produces. A later review may remapping further classifier labels to
dedicated object types; that is not part of Phase 2.
