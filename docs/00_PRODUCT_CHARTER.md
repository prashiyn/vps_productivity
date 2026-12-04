# 00 — Product Charter

**System:** VPS Business Operating System (VPS-BOS)
**Module:** VPS Work Control Tower (WCT) — the MVP
**Status:** Approved direction; architectural fork pending (§7)

---

## 1. The problem, stated honestly

VPS today operates in the email era. Customer RFQs, service requests, meeting invites,
exhibition invitations, supplier quotations, and general information all arrive as a stream
of emails — mixed with personal mail, spread across multiple mailboxes, with no
professional email discipline in a manufacturing setting.

The surface complaint is "too many emails." The **real** failure is deeper:

> VPS has **no reliable, company-wide system of record** for the commitments, requests,
> decisions, responses, and follow-ups that flow through it every day.

The consequences are predictable and expensive:

- RFQs are seen late, or opened and never answered because information was missing.
- Communications land in one person's inbox and die there — no one else knows they exist.
- Service requests are not tracked or traced, so response is inconsistent.
- Supplier quotations are lost or forgotten.
- Meetings and important events are missed or under-prepared.
- The organisation runs on **firefighting** — urgent-urgent activity, missed
  opportunities, and reputational cost — because nothing is visible until it is already a
  crisis.

Management (you) gets the picture too late, or never.

**This is an operational-visibility and accountability problem, not an email problem.**
That distinction determines the entire architecture.

---

## 2. Vision

> Every important business communication entering VPS — by email, phone, meeting, WhatsApp,
> verbal conversation, or document — becomes **visible, classified, owned, tracked, and
> traceable**.

And, as the system matures:

> The system does not merely report what happened. It continuously surfaces what needs to
> happen next, who owns it, when it is due, what is missing, and eventually helps complete
> the work.

The mature operating loop:

```
Communication (email · meeting · phone)
        ↓  AI
   Business Object
        ↓
 Owner · Status · Deadline
        ↓
   Next Action
        ↓
      Work
        ↓
   Completion
        ↓
Knowledge → Management data → Decisions
```

---

## 3. Design principles (these are load-bearing — do not violate them)

1. **Email is not the master record.** The Business Object is. Email is one source that
   feeds it. This single decision prevents the system from degenerating into a smarter
   inbox.

2. **One common object engine, not twenty modules.** Every tracked thing — RFQ, service
   request, supplier quote, meeting, event, information, task — shares one core object with
   common fields, states, ownership, and a thread. Type-specific fields sit *on top* of the
   common engine. This is the difference between a coherent system and a collection of
   disconnected mini-apps.

3. **Single accountable owner.** Every actionable object has exactly one owner — a named
   person, never "Sales" or "Engineering." Supporting roles (team, contributors, approver,
   observer) exist, but accountability is singular. Anything without an owner is loudly
   visible in an "Unowned" queue. *This is the highest-leverage, lowest-cost win in the
   whole system.*

4. **Nothing falls through the cracks.** The system's job is to continuously detect
   leakage — unanswered mail, unassigned communications, overdue tasks, missed commitments,
   silence on an open thread — and surface it as **exceptions**, not as notification noise.

5. **The AI observes and recommends before it acts.** Four levels: Observe → Recommend →
   Prepare (draft) → Execute. The MVP lives almost entirely at Observe + Recommend. Auto-
   sending email is a late-phase capability, earned only after the earlier phases are
   stable.

6. **Confidence-gated automation.** Every AI-derived field carries a confidence score.
   High-confidence items flow automatically; medium-confidence items are *suggested* for
   human confirmation; low-confidence items go to a **Needs Review** queue. The AI never
   silently mutates the record of truth.

7. **The LLM never writes to the database directly.** An application/service layer always
   sits between the model and the record. The model produces structured output; the
   application decides what to do with it. This keeps the system auditable and the AI
   provider swappable.

8. **Every screen answers three questions:** What happened? What is happening? What needs
   to happen next? If a screen cannot answer those, it does not belong in the MVP.

9. **Decouple from the Knowledge System for now; design for it later.** VPS already has (or
   is building) an Enterprise Knowledge System with its own ontology, provenance, and
   extraction. Do **not** couple the MVP to it — that is premature integration and it will
   stall the MVP. Build clean, self-contained masters here, and expose a clean interface so
   the Knowledge System can plug in when both are ready. (See §6.)

10. **Build on what VPS already has where it saves months.** VPS already runs Frappe /
    ERPNext. That platform already provides much of the "common object engine" this design
    calls for. Whether to build on it is the one open architectural decision (§7) — but the
    principle is: do not green-field infrastructure that already exists and is paid for
    unless there is a concrete reason.

---

## 4. Scope of the MVP — the hard boundary

The MVP is **VPS Work Control Tower — Email Control Tower**. Its job is a single sentence:

> Every relevant inbound business email is captured, understood, classified into the right
> category, assigned an owner (or explicitly parked as informational), given a status and a
> next action, and is fully traceable back to its source.

### In scope for MVP

- **Sources:** Gmail (server-side, already available) + manual user entry + file upload.
- **One common Business Object engine** handling all seven MVP object types.
- **Object types:** RFQ / Quotation, Service Request, Supplier Quote, Meeting,
  Event / Invitation, Information, Task.
- **Email ingestion:** fetch, thread reconstruction, attachment extraction,
  sender/recipient identification.
- **AI classification + extraction** at Level 1–2 (observe + recommend), confidence-gated,
  with a Needs Review queue.
- **Ownership, status, priority, next action, due date** on every object.
- **Business Thread** (read + manual enrichment: notes, logged calls/verbal conversations,
  file uploads).
- **~5 screens:** Triage / Inbox, Work List, Business Thread, My Work, Control Tower — plus
  a thin Masters / Admin.
- **Minimal notifications:** a daily digest and critical-only alerts. No notification storm.
- **Full activity ledger and audit trail** from day one.

### Explicitly OUT of scope for MVP (do not build these first)

CRM · ERP replacement · WhatsApp / voice ingestion · autonomous or automatic email
sending · a complex workflow engine · a mobile app · elaborate BI · dozens of object types
· sophisticated multi-agent orchestration · a company-wide vector database · deep
integration with the Knowledge System.

Each of these has a home on the roadmap (`03_ROADMAP.md`). None belongs in the first
release.

---

## 5. Success criteria (measurable — these are the MVP acceptance bar)

The MVP is successful when all eight hold:

1. **Capture:** ≥ 95% of relevant inbound business emails appear somewhere in WCT.
2. **Classification:** ≥ 90% are correctly classified into the right business category
   (measured against human review over a sample).
3. **Ownership:** 100% of actionable items either have a named owner or appear in the
   Unowned queue — none are invisible.
4. **Status:** Every actionable item has a visible status at all times.
5. **Next action:** Every active item has a stated next action.
6. **Traceability:** Every item traces back to its originating email / document /
   conversation in one click.
7. **Management visibility:** Management can see overdue and unowned work **without asking
   any employee**.
8. **Conversational update:** An employee can enrich an item (log a call, add context) in
   natural language, and the system structures it correctly.

If those eight hold, the MVP has changed how VPS operates. Everything after is amplification.

---

## 6. Relationship to existing VPS systems

VPS is assembling a **digital foundation**, of which this is one layer. Keep the layers
distinct and connected, not merged:

```
                     VPS DIGITAL FOUNDATION

              ┌───────────────────────────────┐
              │        COMMON MASTERS          │
              │ Customers · Suppliers · People │
              │ Products · Machines · Docs     │
              └───────────────┬───────────────┘
                              │
            ┌─────────────────┴──────────────────┐
            │                                     │
   WORK CONTROL TOWER (this)          ENTERPRISE KNOWLEDGE SYSTEM
   "What is happening?"               "What do we know?"
   RFQs · service · meetings ·        facts · evidence ·
   supplier quotes · commitments      technical knowledge
            │                                     │
            └─────────────────┬───────────────────┘
                              │
                        AI ASSISTANT
```

- **Work Control Tower** answers *what is happening / who owns it / by when / what are we
  waiting for / what did we promise.*
- **Knowledge System** answers *what do we know / what does this spec mean / what have we
  learned.*
- **The automation / machine-requirements platform** (the separate Cursor build already
  envisioned) is a *third* layer — it consumes RFQ/customer masters from here to drive
  requirement capture and automation design.

For the MVP: WCT owns its own clean Customer / Supplier / Contact masters. The interface to
the Knowledge System and the automation platform is designed but **not implemented** in the
MVP. Do not block on either.

---

## 7. The one architectural decision that must be made before stack-specific specs

The attached source proposal recommends a green-field stack: Next.js + FastAPI + PostgreSQL
+ pgvector, built from scratch. That is a reasonable default **for a company with no
existing platform.** VPS is not that company — it already runs **Frappe / ERPNext on Frappe
Cloud**.

Frappe's **DocType** model already provides, out of the box, almost exactly what §3
principle 2 describes building from scratch: a common object engine with typed fields,
states/workflows, a timeline, comments, role-based permissions, audit history, list views
with filters, and a REST API. Building the "record of work" layer on Frappe could compress
the MVP substantially.

There are therefore three viable paths:

| Path | What it means | Best when |
|------|---------------|-----------|
| **A. Build on Frappe** | Business Objects = custom DocTypes; ownership/status/audit/list views/permissions come free; a separate lightweight Python service handles Gmail ingestion + AI extraction and writes to Frappe via API | You want the fastest useful MVP and are comfortable inside the Frappe/ERPNext ecosystem you already run |
| **B. Green-field custom** | Next.js + FastAPI + Postgres as the source proposal describes; full control of an AI-native UX; you build the object engine, audit, permissions, list views yourself | You expect the AI-conversation-first UX to be central and limiting inside Frappe, and you want independence from ERPNext |
| **C. Hybrid** | Record-of-work on Frappe (objects, ownership, audit); a **thin custom UI** (Next.js) for the Triage / Thread / Control Tower experience, talking to Frappe's API; Python worker for ingestion + AI | You want Frappe's engine but a modern, AI-native front end |

**My recommendation: start with A (Frappe), with C as the planned evolution.** Rationale:
you already pay for and run Frappe; DocTypes give you the object engine, audit, ownership,
and list views on day one; the genuinely novel work (Gmail ingestion, classification,
extraction, the Business Thread AI panel) is a separate service in either case, so you lose
nothing by putting the record layer on Frappe first. If the Frappe UI proves too limiting
for the Triage / Thread experience, layer a custom Next.js front end over the same API
(path C) without redoing the data model.

**Documents 04–07 (architecture, schema, ingestion/AI spec, Cursor build plan) are written
against whichever path is chosen.** They differ materially between A/C and B — the schema is
DocTypes vs. Postgres tables, the build plan is Frappe app scaffolding vs. Next.js/FastAPI
scaffolding. This is the one decision I need from you before generating them.

---

## 8. Risks and governance flags (address before Phase 1 go-live)

- **Gmail scope and PII.** Server-side access to *all* company mail is powerful and
  sensitive. Decide explicitly: which mailboxes feed WCT, whether personal mail is filtered
  out before AI processing, what the AI is allowed to see, and how long raw email is
  retained. Document staff awareness — people should know their business mail is being
  systematised.
- **Data isolation and permissions.** Who can see whose work? Management sees all; an
  employee sees their own + their team. Enforce this at the data layer, not just the UI.
- **AI misclassification and over-trust.** Confidence gating + Needs Review + a human
  feedback loop exist precisely so wrong AI calls are caught and corrected. Never let the AI
  be the silent last word on the record of truth.
- **Change management.** The system only works if people use it. The Unowned queue and
  My Work view must make the *individual's* life easier from week one, or adoption fails and
  it becomes a management-only reporting tool no one feeds.
