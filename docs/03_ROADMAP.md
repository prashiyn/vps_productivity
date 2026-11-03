# 03 — Phased Roadmap

**Principle:** the MVP must be useful from day one, then grow incrementally. Each phase has a
single goal, a defined scope, and one hard exit metric. Do not start a phase before the
previous phase's exit metric is met.

Effort bands are rough planning estimates (⚠️ to be firmed once the architecture fork in
`00` §7 is decided — a Frappe build is materially faster to first value than green-field).

---

## Phase 0 — Foundation
**Goal:** everything is defined and the first slice is scaffolded.
**Scope:**
- Documents 00–03 (done) + 04–07 (after fork decision).
- Decide the architectural fork (`00` §7).
- Confirm masters, users, teams, object types, status model, ownership model, priority
  model, classification taxonomy, AI extraction schemas.
- Scaffold the repo and the first vertical slice.
- Resolve the Gmail governance questions (`00` §8): which mailboxes, PII handling, retention.

**Exit metric:** the schema exists, the repo is scaffolded, and the Gmail connection reads
one test mailbox.
**Effort band:** 1–2 weeks.

---

## Phase 1 — Email Control Tower (the MVP)
**Goal:** every relevant inbound business email is visible, classified, owned, and traceable.
**Scope:**
- Gmail ingestion · thread reconstruction · attachment extraction.
- AI classification + extraction (Level 1–2), confidence gating, Needs Review.
- One object engine, seven object types.
- Entity matching (domain → email → fuzzy → create/match).
- Ownership + status + priority + next action + due date.
- Screens: Triage, Work List (with presets), Business Thread (read), My Work, Control Tower,
  thin Masters/Admin.
- Activity ledger + audit.
- Minimal notifications (daily digest + critical).
- **No outbound email.**

**Exit metric (the sentence that defines success):**
> Every relevant inbound business email is visible somewhere in VPS and has an owner or is
> explicitly marked informational.

Plus the eight acceptance criteria in `02` §9.
**Effort band:** ~3–5 weeks after Phase 0.

---

## Phase 2 — Business Threads (enrichment depth)
**Goal:** the system becomes genuinely useful for doing work, not just seeing it.
**Spec:** `13_PHASE2_BUSINESS_THREAD_SPECS.md` (current). `10_PHASE2_BUSINESS_THREADS_SPEC.md`
is the original slice plan (Slices 12–18). Basic enrichment shipped in MVP Slice 8;
Phase 2 adds the task lifecycle, dated follow-ups, the waiting register, commitment
views, and the History view.
**Scope:**
- Enrichment depth (confirm-apply, note / call / upload, category-aware re-summary).
- Tasks, deadlines, next-action management; My Work identity (assignee ↔ login user).
- Follow-ups graduated to dated/ownable fields (not commitments).
- Waiting states (internal / external) surfaced as a register with `waiting_since`.
- **Commitment extraction** — "what did we promise?" / "what did the customer promise?"
- Full audit trail surfaced in the UI.

**Exit metric:** an employee can run an entire RFQ or service case end-to-end inside WCT
without leaving it for email — logging calls, adding files, creating tasks, tracking what
each side owes. The waiting register and commitments views are populated and accurate.
**Effort band:** ~3–4 weeks.

---

## Phase 3 — Calendar + Meetings
**Goal:** meetings and events join the activity graph.
**Scope:**
- Google Calendar integration (read).
- Meeting objects link to related RFQs / service cases / customers.
- Meeting prep view ("prepare me for the ABC meeting" → prior interactions, open RFQs,
  pending commitments, last quotation, open service issues).
- Post-meeting capture: minutes, decisions, actions, owners, deadlines → back onto the
  thread.
- Events / exhibitions as objects that spawn leads → RFQs → follow-ups.

**Exit metric:** every customer meeting has a prep view drawn from the thread and produces
tracked follow-up actions on the right objects.
**Effort band:** ~2–3 weeks.

---

## Phase 4 — AI Copilot (Ask VPS)
**Goal:** management and staff query the system in natural language instead of navigating.
**Scope:**
- Conversational answers over structured data first (SQL/list queries), hybrid retrieval for
  narrative history:
  - "Show overdue RFQs." · "What needs my attention?" · "What are we waiting for from
    customers?" · "What supplier quotes are overdue?"
  - "Why is this stuck?" → thread analysis identifying the current blocker + responsible
    person + last activity.
  - "What did we promise ABC?" · "Summarise the last three months with ABC."
- Supplier-quote comparison intelligence (price / lead time / terms / history).

**Exit metric:** the top 10 management questions are answerable in the Ask box without opening
a screen, and "why is this stuck?" returns an accurate blocker for a sample of delayed
objects.
**Effort band:** ~3–4 weeks.

---

## Phase 5 — Assisted Communication
**Goal:** the system helps *respond*, with a human always in the loop.
**Scope:**
```
Incoming → AI understands → business object → user adds context
        → AI drafts reply → user reviews/edits → approval → send
```
- Draft generation from thread + user comments.
- Attachment selection (e.g. attach the prepared quotation).
- Templates, follow-up scheduling, outbound email threading.
- **Send only after explicit human approval.**

**Exit metric:** a meaningful share of routine replies are AI-drafted and sent after one
human review, with the outbound recorded on the thread.
**Effort band:** ~3–4 weeks.

---

## Phase 6 — Autonomous Workflow (confidence-gated)
**Goal:** only after everything above is stable, let the system act on high-confidence,
low-risk paths.
**Scope (examples):**
- New RFQ → classify → identify customer → assign owner (by learned routing) → create task →
  set deadline → notify owner, automatically for high-confidence cases.
- Overdue supplier quote → draft reminder → request approval → send.
- Detect a blocked RFQ and recommend precisely what must happen.

**Exit metric:** high-confidence routine flows run without human triage while remaining fully
audited and reversible, with measured error rate below an agreed threshold.
**Effort band:** ongoing; gate strictly on measured accuracy.

---

## What we deliberately do NOT build early (and why)

| Not now | Why | When |
|---------|-----|------|
| Full CRM / ERP | VPS runs ERPNext; WCT is the work/communication layer, not a system-of-everything | Never as a replacement; integrate instead |
| WhatsApp / voice ingestion | Manual conversation capture proves the value at a fraction of the cost | Post-MVP, after Phase 2 |
| Autonomous email sending | Trust must be earned across Phases 1–5 first | Phase 6 |
| Complex workflow engine | The status ladder + tasks cover MVP needs | Only if a real need emerges |
| Company-wide vector DB | Structured queries answer most management questions; hybrid retrieval is targeted | Phase 4, scoped |
| Knowledge System coupling | Premature integration stalls the MVP | After both systems are stable |
| Mobile app | Web-responsive is enough to prove and adopt | Post-Phase 3 if demand is real |
| Dozens of object types | The engine makes new types cheap; add on demand | As real work requires |

---

## Sequencing summary

```
Phase 0  Foundation            → schema + first slice scaffold + Gmail read
Phase 1  Email Control Tower   → MVP: capture · classify · own · trace   ★ ship here
Phase 2  Business Threads      → tasks · follow-ups · waiting · commitments · History  (docs/13)
Phase 3  Calendar + Meetings   → meetings join the graph · prep views
Phase 4  AI Copilot            → Ask VPS · why-stuck · what-we-promised
Phase 5  Assisted Comms        → draft → review → send (human-approved)
Phase 6  Autonomous Workflow   → confidence-gated automation
```

The star marks the point at which VPS's operating behaviour has already changed. Everything
after Phase 1 amplifies a system that is already earning its keep.
