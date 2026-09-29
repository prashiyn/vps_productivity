# 07 — Cursor Build Plan

How to build the MVP in Cursor **one vertical slice at a time**. Do not hand Cursor a single
"build the whole system" prompt — it produces a fragile application. Each slice below has a
scope, a definition-of-done, and a ready-to-paste Cursor prompt.

**Depends on:** `04` (architecture), `05` (schema), `06` (AI spec).

---

## 1. Repository structure (monorepo)

```
/vps_productivity - this folder
├── /docs                     # these documents — keep as Cursor context
├── /.cursor
│   └── rules                 # project rules (see §2)
├── /backend                  # FastAPI
│   ├── /app
│   │   ├── /api              # routers: auth, objects, activities, triage, masters, search
│   │   ├── /models           # SQLAlchemy models (from 05)
│   │   ├── /schemas          # Pydantic request/response + AI contract models (from 06 §7)
│   │   ├── /services         # business logic (object engine, triage, routing, applying AI output)
│   │   ├── /ai               # AIService abstraction + providers + /prompts
│   │   ├── /core             # config, security, RBAC, audit, db session
│   │   └── main.py
│   ├── /alembic              # migrations
│   └── pyproject.toml
├── /workers                  # Celery
│   ├── /tasks                # gmail_ingest, classify_extract, attachment_ocr, summarize, digest
│   ├── celery_app.py
│   └── beat_schedule.py
├── /integrations             # adapters (all stubbed for MVP)
│   ├── gmail/                # implemented in Phase 1
│   ├── calendar/             # Phase 3 stub
│   ├── erp/                  # stub (ErpAdapter)
│   └── knowledge/            # stub (KnowledgeAdapter)
├── /frontend                 # Next.js (App Router) + TS + Tailwind + shadcn/ui
│   ├── /app                  # routes: /triage /work /object/[id] /my-work /control-tower /admin
│   ├── /components
│   ├── /lib                  # api client, auth, types (generated from OpenAPI)
│   └── package.json
├── /tests                    # backend unit/integration; AI evaluation; e2e
├── docker-compose.yml        # postgres, redis, minio, backend, workers, frontend
└── README.md
```

---

## 2. `.cursor/rules` — give Cursor the guardrails up front

Create `/.cursor/rules` with, at minimum:

```
- Read /docs/00..07 before generating code. They are the source of truth.
- The LLM never writes to the database. AI output is validated by Pydantic and applied by a
  service-layer function that writes the DB and an audit_log entry. (04 §2, 06)
- One common business_object engine; type-specific fields live in *_details tables. Never
  create a separate table graph per object type. (01, 05)
- Every actionable object has one owner or appears in the Unowned queue. (00 §3.3)
- All heavy/AI work runs in Celery workers, never in the API request path. (04 §4)
- Enforce RBAC/data-isolation at the query layer, not just the UI. (04 §6.1)
- External systems (ERP, Calendar, Knowledge) are behind adapter interfaces, stubbed in MVP.
- Build strictly in the slice order in /docs/07 §4. Do not scaffold future-phase features.
- Prompts live in /backend/app/ai/prompts as files, not inline. (06 §8)
```

---

## 3. Build order at a glance

```
Slice 0  Foundation & scaffolding      (repo, docker-compose, DB, auth, health)
Slice 1  Schema & object engine        (models, migrations, CRUD service, audit)
Slice 2  Gmail ingestion → raw_email   (fetch, dedupe, thread, attachments)
Slice 3  Classify + extract + apply    (AIService, confidence gate, object create)  ★ core loop
Slice 4  Triage screen                 (accept/edit/reject, entity match, feedback)
Slice 5  Business Thread (read)        (timeline, docs, people, type panel, summary)
Slice 6  Work List + presets           (filters = dashboards, inline edits)
Slice 7  My Work + Control Tower       (individual + management views)
Slice 8  Enrichment (notes/calls)      (add conversation → parse → apply, tasks)
Slice 9  Masters/Admin + routing       (orgs/contacts/users/teams, routing rules, ingest config)
Slice 10 Notifications + digests       (critical alerts, daily digests)
Slice 11 Acceptance hardening          (run the 8 criteria in 02 §9 against real traffic)
```

Slice 3 is the heart. Slices 0–5 deliver the first end-to-end loop (`02` §3). Ship internally
after Slice 7; harden through 11.

---

## 4. Slices in detail (scope · definition-of-done · Cursor prompt)

### Slice 0 — Foundation & scaffolding
**Scope:** monorepo; docker-compose (postgres, redis, minio, backend, workers, frontend);
FastAPI app with `/health`; Next.js app shell; Google OAuth login restricted to the VPS
domain (with **local/dev auto-auth** when `GOOGLE_CLIENT_ID` is unset — see `04` §6.1);
`.cursor/rules`; config via env.
**DoD:** `docker compose up` runs everything; a VPS-domain user can log in (or local auto-
auth works without OAuth); `/health` is green; CI runs lint + empty test suite.
**Cursor prompt:**
> Using /docs/04 and /docs/07, scaffold the monorepo exactly as in 07 §1. Create a
> docker-compose with postgres 16 (pgvector, pg_trgm), redis, minio, backend (FastAPI),
> workers (Celery), and frontend (Next.js App Router + Tailwind + shadcn/ui). Add a FastAPI
> /health endpoint and app config from environment variables. Implement Google OAuth login
> restricted to our Workspace domain, with RBAC roles admin/manager/member. When
> GOOGLE_CLIENT_ID is empty in local/dev, auto-auth as a manager so Admin health APIs work;
> Sign-in must redirect to the frontend origin. Add /.cursor/rules from 07 §2. No business
> features yet.

### Slice 1 — Schema & object engine
**Scope:** all tables/enums from `05` as SModels + Alembic migration; a generic object-engine
service (create/update object, change owner/status/due with **audit_log** writes); code
sequence for `business_object.code`.
**DoD:** migration builds the full schema; a unit test creates an RFQ object, changes its
owner, and asserts an audit_log row; RBAC visibility scope function exists and is unit-tested.
**Cursor prompt:**
> Implement the full schema in /docs/05 as SQLAlchemy 2.0 models and one Alembic migration
> (enums, business_object + all *_details, activity, document, commitment, ai_extraction,
> classification_feedback, routing_rule, email_thread, raw_email, audit_log, notification,
> object_embedding). Build an object-engine service with functions to create/update objects
> and to change owner/status/priority/due — each writing an audit_log entry. Generate
> business_object.code as TYPE-YEAR-##### per type. Add the RBAC query-scope helper. Unit-test
> object creation + an owner change producing an audit row.

### Slice 2 — Gmail ingestion → raw_email
**Scope:** Gmail adapter (domain-wide delegation, `gmail.readonly`); Celery `gmail_ingest`
(incremental per mailbox, Redis single-flight lock, history cursor only on clean pass);
**cross-mailbox de-dupe** on `rfc_message_id` with race-safe upserts + `raw_email_mailbox`
sightings; RFC `References`/`In-Reply-To` → `email_thread`; HTML→text body derivation when
plain is empty; attachment extraction to MinIO + `document` rows; pre-AI rule filtering.
**DoD:** two fixture mailboxes with the same CC'd message → one `raw_email`, two
`raw_email_mailbox` rows; a reply joins the same `email_thread`; re-running / concurrent
ingest creates no duplicates and no hard UniqueViolation failures; HTML-only messages get
usable `body_text`; personal/newsletter mail is filtered by config.
**Cursor prompt:**
> Per /docs/06 §2–§3 and /docs/05 §7, implement the Gmail adapter (service account,
> domain-wide delegation, gmail.readonly) behind an interface, and a Celery task gmail_ingest
> that incrementally pulls new mail per mailbox under a Redis lock. Persist sightings in
> raw_email_mailbox (unique mailbox + gmail_message_id). Upsert canonical raw_email on
> normalized rfc_message_id (fallback_hash if Message-ID missing) with savepoint-safe
> conflict handling so concurrent mailbox copies become sightings. Derive body_text from
> body_html when plain text is empty. Reconstruct email_thread via rfc_thread_key; map
> per-mailbox gmail_thread_id via email_thread_gmail_ref. First sighting only: extract
> attachments to MinIO as document rows. Advance mailbox_sync_state.history_id only after a
> clean pass; provide reset_mailbox_sync to re-bootstrap. Add configurable pre-AI filtering
> (labels/senders/domains). Add a beat schedule. Do not classify yet.

### Slice 3 — Classify + extract + apply  ★
**Scope:** `AIService` abstraction + **LiteLLM** + `config/llm_config.yml` task→model map +
file-based prompts (`06` §8); Pydantic AI contracts (`06` §7); Celery `classify_extract`;
deterministic entity resolution (`06` §3); the **apply** service that creates/updates
`business_object` under the confidence gate (`06` §6), writes `ai_extraction` +
`EMAIL_RECEIVED` activity, applies `routing_rule`. Classify **once per canonical raw_email**
(never on duplicate mailbox sightings).
**DoD:** an RFQ test email becomes an `RFQ-2026-#####` with org/contact resolved (or flagged),
suggested owner/priority/due, an ai_summary, ai_extraction rows with confidences, and correct
routing into pre-confirmed / suggested / needs-review by threshold. Same mail in a second
mailbox does not create a second object. Invalid model JSON → error state + Needs Review,
never a bad write.
**Cursor prompt:**
> Per /docs/06, implement the AIService Protocol with classify/extract/summarize, LiteLLM
> behind it using config/llm_config.yml for per-task models, and prompts as files in
> /backend/app/ai/prompts. Define Pydantic models for the classification and extraction
> contracts in 06 §7 (parse-or-fail). Implement deterministic entity resolution
> (domain→email→fuzzy via pg_trgm→create/match) from 06 §3. Implement a Celery task
> classify_extract and a service apply_extraction that, under the confidence gate in 06 §6,
> creates/updates a business_object once per canonical raw_email, writes ai_extraction rows
> with confidence and model_ref, appends an EMAIL_RECEIVED activity, and applies matching
> routing_rule. The LLM must never write the DB directly. Invalid/low-confidence output
> routes to Needs Review. Duplicate mailbox sightings must not re-classify.

### Slice 4 — Triage screen
**Scope:** `/triage` UI + endpoints; list pending/suggested/needs-review; per-item accept /
edit / reject / reassign; entity match-or-create; bulk-accept high-confidence; every decision
→ activity + `classification_feedback`.
**DoD:** a user clears an item in one click when confident; edits correct fields and persist;
rejects mark non-business; Needs Review lets a human classify; feedback rows are written.
**Cursor prompt:**
> Per /docs/02 Screen 1 and /docs/06 §10, build the Triage screen and its API. Show pending,
> suggested, and needs-review items with AI category+confidence, matched org/contact (or a
> match/create step), suggested owner/priority/due, and a one-line summary with a link to the
> source email. Support accept/edit/reject/reassign and bulk-accept. Every decision writes an
> activity and a classification_feedback row, and (on accept) finalises the business_object.

### Slice 5 — Business Thread (read)
**Scope:** `/object/[id]`; header with the three questions; type-specific panel; ai_summary;
timeline of activities; documents (with extracted-text preview); people; tasks; one-click
open-source.
**DoD:** every MVP field renders; timeline is chronological with author/source/AI
interpretation; source opens in one click (traceability criterion).
**Cursor prompt:**
> Per /docs/02 Screen 3, build the Business Thread page. Header must render What happened /
> What is happening / What needs to happen next from the object fields. Show the type-specific
> panel (01 §4), ai_summary, the activity timeline (author, timestamp, source, ai_interpretation),
> documents with extracted-text preview, people, and tasks. Provide one-click open-source for
> any timeline item.

### Slice 6 — Work List + presets
**Scope:** `/work` unified list; columns per `02` Screen 2; saved presets = the dashboards;
sort/filter/group-by; inline owner/status/due edits (audited); value roll-up for Quotations;
full-text search via `search_tsv`.
**DoD:** each preset returns the correct subset with correct derived states; inline edits
audit; Unowned/Overdue/At-risk presets are accurate.
**Cursor prompt:**
> Per /docs/02 Screen 2 and /docs/05 §10, build the Work List with the columns and saved
> presets listed (Quotations, Service, Supplier Quotes, Meetings & Events, Information,
> Overdue, Unowned, Waiting-external, At-risk). Compute derived states in queries. Support
> sort/filter/group-by, audited inline edits of owner/status/due, a ₹ value roll-up for the
> Quotations preset, and full-text search over search_tsv.

### Slice 7 — My Work + Control Tower
**Scope:** `/my-work` (overdue/today/this-week/waiting/new for the current user) and
`/control-tower` (management counts + pipeline strip, every number links to a filtered Work
List).
**DoD:** My Work shows exactly the user's owned/next-action items; Control Tower counts
reconcile with Work List presets; overdue + unowned visible on load.
**Cursor prompt:**
> Per /docs/02 Screens 4 and 5, build My Work (current user's overdue/today/this-week/waiting/
> new with quick actions) and the Control Tower (Urgent/New/Waiting/Meetings/Unowned/At-risk
> counts plus an RFQ/Service/Supplier pipeline strip). Every count links to the matching Work
> List preset and must reconcile with it.

### Slice 8 — Enrichment (notes / calls / files)
**Scope:** "Add conversation / note", "Log a call", "Upload document" on the Thread;
`AIService.parse_enrichment` (`06` §7.3); apply confirmed field updates + tasks; retain
`original_text` verbatim.
**DoD:** a natural-language note appends a `verbal_conversation` activity with original text,
proposes field updates + tasks with confidence, and applies them only on confirm.
**Cursor prompt:**
> Per /docs/02 §5 and /docs/06 §7.3, add enrichment to the Thread: add-note, log-call,
> upload-document. Implement AIService.parse_enrichment returning the EnrichmentResult contract.
> Append the activity with original_text verbatim, then show proposed field updates and tasks
> for the user to confirm before applying. Applied changes are audited.

### Slice 9 — Masters/Admin + routing
**Scope:** CRUD for organization/contact/user/team; **assignee** owners (mailbox sync +
Admin CRUD, idempotent with `GMAIL_MAILBOXES`); org merge + alias/domain write-back;
routing-rule editor; Gmail ingest config (mailboxes, filters); ingest-health /
acceptance invariants panels.
**DoD:** creating/merging an org updates matching; a routing rule changes future suggested
owners; Admin assignee + same address in `GMAIL_MAILBOXES` stays one row; ingest config and
health panels work under local auto-auth.
**Cursor prompt:**
> Per /docs/02 Screen 6 and /docs/05 §7b, build Masters/Admin: CRUD for organizations,
> contacts, users, teams; assignable owners (seed from GMAIL_MAILBOXES, Admin add/edit;
> sync must not duplicate or 409 when email already exists); an org-merge with alias/domain
> write-back that feeds entity resolution; a routing_rule editor (06 §10); Gmail ingestion
> settings (mailboxes, pre-AI filters); and ingest health + acceptance invariant readouts.

### Slice 10 — Notifications + digests
**Scope:** critical-only immediate alerts; per-user daily digest; management daily digest
(`02` §8); Celery `digest_notify`.
**DoD:** digests generate on schedule with correct counts; only the defined critical events
alert immediately.
**Cursor prompt:**
> Per /docs/02 §8, implement notifications: immediate alerts only for critical service /
> overdue high-value RFQ / unassigned critical work, a per-user daily digest, and a management
> daily digest, via a Celery digest_notify task. Keep it quiet — exceptions, not a stream.

### Slice 11 — Acceptance hardening
**Scope:** run the eight acceptance criteria (`02` §9) against a week of real (staging)
mailbox traffic; tune confidence thresholds; fix classification/extraction gaps; add an
ingestion-health dashboard.
**DoD:** all eight criteria pass on staging; thresholds recorded; ingestion dashboard live.
**Cursor prompt:**
> Per /docs/02 §9, create an evaluation harness that measures capture rate, classification
> accuracy on a labelled sample, and the ownership/status/next-action/traceability invariants
> against staging mailbox data. Add an ingestion-health dashboard (pulled/classified/auto-created/
> review/error). Surface tunable confidence thresholds as config.

---

## 5. Testing (per `/tests`)

- **Unit:** object-engine transitions + audit; entity resolution; confidence gating; contract
  parsing (valid + malformed model output).
- **Integration:** ingest → classify → apply → Triage accept, end to end on a fixture mailbox.
- **AI evaluation:** labelled email set; track classification accuracy and extraction field
  accuracy over time; gate prompt changes on it.
- **E2E (frontend):** Triage accept flow; Thread enrichment; Control Tower → Work List drill.

---

## 6. Definition of "MVP shipped"

Slices 0–11 complete **and** all eight acceptance criteria in `02` §9 pass on staging with a
week of real traffic. At that point WCT is doing the job in the charter sentence — every
relevant inbound business email is visible, owned or informational, and traceable — and Phase
2 (enrichment depth, graduated follow-ups, commitments, waiting register, audit UI — see
`10_PHASE2_BUSINESS_THREADS_SPEC.md`) builds on a system already earning its keep. Slice 8
already shipped basic enrichment; Phase 2 does not rebuild it from scratch.

---

## 7. Guardrails to repeat to Cursor throughout

- Build only the current slice; do not scaffold future phases.
- Respect the LLM-never-writes-DB boundary in every AI slice.
- Keep the one object engine; resist per-type table graphs.
- Enforce visibility at the query layer.
- Keep prompts in files; keep providers behind `AIService`; keep external systems behind
  adapter stubs.
