# VPS Business Operating System — Documentation

**First module: VPS Work Control Tower**
*Communication → Work → Knowledge → Action*

This repository holds the product, domain, and implementation specifications for the VPS
Work Control Tower — the system that turns the chaotic inbound stream of emails, calls,
meetings, and documents into **owned, tracked, traceable business objects** that
management can see without asking anyone.

---

## What this system is (and is not)

It is **not** an email application. Email is only the first data source. The product is a
**system of record for commitments, requests, responses, and follow-ups** across VPS,
regardless of whether a thing arrived by email, phone, meeting, WhatsApp, or a corridor
conversation.

The single load-bearing idea:

> **Email is not the master record.**
> Email → Business Object → Activity Timeline → Next Action.

---

## Document set

The specification is deliberately kept to a **tight, buildable set** rather than a large
documentation project. Documents are numbered in build-dependency order.

| # | Document | Status | Purpose |
|---|----------|--------|---------|
| 00 | `00_PRODUCT_CHARTER.md` | ✅ Complete | Problem, vision, principles, MVP boundary, success criteria, non-goals |
| 01 | `01_DOMAIN_MODEL.md` | ✅ Complete | Object engine, object types, fields, states, ownership, masters, threads — **stack-agnostic** |
| 02 | `02_MVP_FUNCTIONAL_SPEC.md` | ✅ Complete | Exact MVP: screens, features, flows, acceptance criteria |
| 03 | `03_ROADMAP.md` | ✅ Complete | Phase 0 → Phase 6, exit criteria per phase, what we deliberately defer |
| 04 | `04_ARCHITECTURE_AND_BUILD_DECISION.md` | ✅ Complete | Green-field stack decision, service topology, integration seams |
| 05 | `05_DATA_SCHEMA.md` | ✅ Complete | PostgreSQL DDL — enums, object engine, assignee owners, detail tables, activities, ingestion, audit |
| 06 | `06_EMAIL_INTELLIGENCE_AND_AI_SPEC.md` | ✅ Complete | Ingestion pipeline (multi-mailbox, HTML bodies, cursor safety), taxonomy, extraction, confidence, prompts |
| 07 | `07_CURSOR_BUILD_PLAN.md` | ✅ Complete | Repo structure, 12-slice vertical sequence, paste-ready Cursor prompts, definition-of-done |
| 08 | `08_EMAIL_INBOUND_CLASSIFICATION.md` | ✅ Complete | Classifier labels, contracts, prompts (fine-grained `primary_category`) |
| 09 | `09_CATEGPRY_AWARE_SUMMARY.md` | ✅ Complete | Summary families + category-aware thread summarization |
| 10 | `10_PHASE2_BUSINESS_THREADS_SPEC.md` | ✅ Complete | Original Phase 2 slice plan (Slices 12–18). Current behaviour is doc 13 |
| 11 | `11_FINANCE_ACCOUNTS.md` | ✅ Complete | Finance / accounts object |
| 12 | `12-PURCHASE_ORDER.md` | ✅ Complete | Purchase and purchase-order objects |
| 13 | `13_PHASE2_BUSINESS_THREAD_SPECS.md` | ✅ Current | **Current Phase 2 spec** — shipped taxonomy plus tasks, follow-ups, waiting, commitments, History |

**Architecture decided: green-field.** Next.js + FastAPI + PostgreSQL + Celery, with
existing systems (ERPNext, Knowledge System, automation platform) integrated later via APIs
across clean boundaries. Documents 00–03 are stack-agnostic; 04–07 are written against this
stack; 08–09 extend AI behaviour; 10 is the original Phase 2 slice plan and **13 is the
current Phase 2 spec** (11–12 cover finance and purchase orders). See
`00_PRODUCT_CHARTER.md` §7 and `04_ARCHITECTURE_AND_BUILD_DECISION.md`.

---

## How to use this with Cursor

1. Do **not** hand Cursor a single "build the whole system" prompt — that produces a
   fragile application.
2. Point Cursor at this `/docs` folder as persistent context (`.cursor/rules` or the docs
   themselves).
3. Build **one vertical slice at a time**, in the sequence defined in
   `07_CURSOR_BUILD_PLAN.md`, each with its own definition-of-done.
4. The first slice is the smallest end-to-end loop: *Gmail → classify → create RFQ object →
   owner + status + next action + due date → appears on Triage and Thread screens.* Get
   that working before anything else.

---

## Naming convention used in these docs

- **VPS Business Operating System (VPS-BOS)** — the umbrella. Room for projects,
  purchasing, sales orders, service, CRM, and management intelligence later.
- **VPS Work Control Tower (WCT)** — the first module and the subject of this MVP.
- **Business Object** — any tracked unit of work (RFQ, Service Request, Supplier Quote,
  Meeting, Event, Information, Task).
- **Business Thread** — the complete timeline of everything that happened / is happening /
  must happen around one Business Object.
- **Activity** — a single dated event on a thread (email, call, note, status change, etc.).
