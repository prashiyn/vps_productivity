# 04 — Architecture & Build Decision

**Decision:** **Green-field** custom build. No dependency on Frappe/ERPNext at the data or
application layer. Existing systems (ERPNext, the Enterprise Knowledge System, the
automation/machine-requirements platform) integrate **later, via APIs**, across clean
boundaries defined here.

**Depends on:** `00`–`03`. **Unblocks:** `05` (schema), `06` (ingestion/AI), `07` (build
plan).

---

## 1. Why green-field (and what it costs)

- **Full control of an AI-native UX.** The Triage → Thread → Ask experience is the product;
  we don't want to bend it around another platform's page model.
- **Independence.** WCT is not tied to ERPNext's release cycle, permissions model, or
  upgrade path.
- **Clean integration later.** ERPNext, the Knowledge System, and the automation platform
  are consumers/providers behind versioned APIs — not embedded dependencies.

The cost we accept: we build the object engine, audit, permissions, and list views
ourselves instead of inheriting them. §2–§7 keep that cost contained by choosing boring,
proven components and one strict layering rule.

---

## 2. The one non-negotiable rule

> **The LLM never writes to the database.**

The model emits **structured output**; a deterministic **application/service layer**
validates it and decides what to persist. This keeps the system auditable, testable, and
provider-swappable. Every AI capability in `06` obeys this.

```
LLM  ──(structured JSON + confidence)──►  Application layer  ──►  Database
                                          (validate · gate · apply · audit)
```

---

## 3. Technology stack

| Layer | Choice | Notes |
|-------|--------|-------|
| Frontend | **Next.js (App Router) + React + TypeScript** | Tailwind CSS; TanStack Query for server state; shadcn/ui for components |
| Backend API | **Python + FastAPI** | Pydantic v2 models; SQLAlchemy 2.0 ORM; Alembic migrations |
| Database | **PostgreSQL 16** | Primary store; JSONB for flexible fields; native full-text search |
| Vector search | **pgvector** (same Postgres) | For Phase 4 hybrid retrieval; minimal in MVP. No separate vector DB |
| Queue / async | **Redis + Celery** | Ingestion, extraction, OCR run as background jobs (arq is an acceptable async-native alternative) |
| Object storage | **S3-compatible** | MinIO locally; S3 or Google Cloud Storage in production |
| Auth | **Google OAuth (Workspace)** | Login restricted to the VPS Workspace domain |
| Email access | **Gmail API + domain-wide delegation** | Server-side service account; see `06` §2 |
| LLM | **LiteLLM behind `AIService`** | Task→model map in `config/llm_config.yml`; API keys in `.env`; vendor never leaks into business logic |
| Containerisation | **Docker + docker-compose** | One command to run the whole stack locally |

**Design rule for the LLM dependency:** all model calls go through a single `AIService`
interface (`classify`, `extract`, `summarize`, `parse_enrichment`, `extract_commitments`).
The implementation uses LiteLLM so different tasks can use different models (e.g. flash for
classify, stronger model for extract). Business code depends on the interface, never on a
vendor SDK or LiteLLM outside `backend/app/ai/`.

---

## 4. Service topology

```
                         ┌──────────────────────────────┐
                         │   Next.js frontend (SSR/CSR)  │
                         │  Triage · Work List · Thread  │
                         │  My Work · Control Tower      │
                         └───────────────┬──────────────┘
                                         │ HTTPS / JSON (REST)
                                         ▼
                         ┌──────────────────────────────┐
                         │      FastAPI backend (API)    │
                         │  auth · objects · activities  │
                         │  masters · triage · search    │
                         │  AIService abstraction        │
                         └───┬───────────┬───────────┬───┘
                             │           │           │
                 ┌───────────▼──┐  ┌─────▼─────┐  ┌──▼───────────┐
                 │  PostgreSQL  │  │   Redis   │  │ Object store │
                 │  + pgvector  │  │  (broker) │  │  (S3/MinIO)  │
                 └──────────────┘  └─────┬─────┘  └──────────────┘
                                         │
                              ┌──────────▼───────────┐
                              │   Celery workers      │
                              │  · gmail_ingest       │
                              │  · classify_extract   │
                              │  · attachment_ocr     │
                              │  · summarize          │
                              │  · digest_notify      │
                              └──────────┬────────────┘
                                         │
                        ┌────────────────┼─────────────────┐
                        ▼                ▼                 ▼
                   Gmail API       Google Calendar     LLM provider
                   (Phase 1)         (Phase 3)         (via AIService)
```

**Why workers are separate:** ingestion, classification, extraction, OCR, and summarisation
are slow and bursty. They must never block the API. The API stays fast and synchronous; all
heavy/AI work is queued.

---

## 5. Request/data flow for the first vertical slice

```
Celery beat (poll every N min)
  → gmail_ingest (Redis single-flight lock)
  → pull new messages from each connected mailbox (bootstrap if no historyId;
      else Gmail history.list). On per-message failure, do NOT advance that mailbox's cursor.
  → insert raw_email_mailbox (unique mailbox + gmail_message_id)
  → upsert canonical raw_email on rfc_message_id (normalized Message-ID)
      · race-safe: UniqueViolation → re-select existing row
      · if already known → sighting only; do NOT re-classify or create another object
  → reconstruct email_thread via rfc_thread_key (References / In-Reply-To); same race-safe upsert
  → map mailbox gmail_thread_id via email_thread_gmail_ref
  → first sighting only: extract bodies (plain text, else derive from HTML) + attachments
      → object store → document (OCR queued)
  → resolve sender/recipients → org/contact (domain→email→fuzzy)
  → enqueue classify_extract (canonical raw_email only)
      → AIService via LiteLLM (task model from config/llm_config.yml)
      → application layer:
          · confidence > 0.95 → create business_object (pre-confirmed, shown in Triage)
          · 0.80–0.95        → create as suggested (needs confirm in Triage)
          · < 0.80           → Needs Review queue
      · write ai_extraction rows (value + confidence + source activity)
      · write EMAIL_RECEIVED activity
  → object visible on Triage, Work List, Control Tower, Thread
Human in Triage: accept / edit / reject  → audited; corrections stored as feedback
```

---

## 6. Cross-cutting concerns

### 6.1 Authentication & authorisation
- Google OAuth; restrict to the VPS Workspace domain (`GOOGLE_ALLOWED_DOMAIN`).
- **RBAC roles:** `admin`, `manager`, `member`. Managers see all; members see own + team.
- **Data isolation enforced at the query layer**, not just the UI — every list endpoint
  applies the caller's visibility scope server-side.
- **Local / MVP without OAuth client:** when `GOOGLE_CLIENT_ID` is empty and `APP_ENV` is
  `local` / `dev` / `development`, the API auto-authenticates as a shared `dev@…` operator
  (promoted to `manager`) so Admin diagnostics (`/api/ingest/health`,
  `/api/acceptance/invariants`) and Work screens work without Google login. Sign-in
  (`/api/auth/login`) in that mode sets the same session and redirects to the frontend
  origin (not the API root). Production/staging with a real OAuth client still require a
  Workspace domain session.

### 6.2 Audit & provenance
- Append-only `audit_log` for every change to a load-bearing field (`00`/`01` list them).
- Every AI-derived value carries confidence + source activity + model ref (`ai_extraction`).

### 6.3 Configuration & secrets
- Secrets in a secret manager (or `.env` locally, never committed): Google service-account
  key (`config/credentials.json`), OAuth client, LLM API keys, DB URLs.
- Non-secret LLM routing: `config/llm_config.yml` (task → model). Committable.
- Scraped mailboxes: `GMAIL_MAILBOXES` (comma-separated). Adding a mailbox that already
  exists as an Admin **assignee** must not error — see §6.5 / `02` Screen 6.

### 6.4 Observability
- Structured logging with a request/correlation id threaded through API → worker.
- A minimal ingestion dashboard (`GET /api/ingest/health`): messages pulled, pending,
  classified, linked, review, error, ignored. Admin UI surfaces the same JSON.

### 6.5 Idempotency & concurrent multi-mailbox ingest
- Per mailbox: idempotent on `(mailbox, gmail_message_id)` via `raw_email_mailbox`.
- Cross-mailbox: canonical `raw_email` unique on `rfc_message_id` (or `fallback_hash`);
  `email_thread` unique on `rfc_thread_key`.
- **Race-safe upserts:** concurrent workers / overlapping beat runs must treat unique
  violations as “already exists” (savepoint + re-select → mailbox **sighting**), never as
  a hard failure that drops the message.
- **Single-flight ingest:** `gmail_ingest` holds a Redis lock so only one run executes at a
  time.
- **History cursor:** advance `mailbox_sync_state.history_id` only after a **clean** pass for
  that mailbox (zero per-message errors). Otherwise leave the cursor unchanged so the next
  run retries missed IDs. Clearing sync state (`reset_mailbox_sync`) forces a bootstrap
  re-list to heal gaps after outages or races.
- Re-runs and multi-mailbox copies never duplicate objects/activities or re-spend LLM calls
  on sightings.

---

## 7. Integration boundaries (built as seams now, implemented later)

Define these as **outbound/inbound API contracts** so later integration is wiring, not
rework. None are implemented in the MVP; the code leaves clean seams.

| Integration | Direction | Contract seam | When |
|-------------|-----------|---------------|------|
| **ERPNext** | bidirectional | Customer/supplier master sync; push won RFQ → sales order | Post-MVP |
| **Enterprise Knowledge System** | outbound | Push `information` objects + `document.extracted_text` flagged `knowledge_candidate` | After both stable |
| **Automation / machine-requirements platform** | outbound | Push RFQ + customer master + technical requirements to seed requirement capture | Post-MVP |
| **Google Calendar** | inbound | Read events → meeting objects | Phase 3 |

Implementation guidance: put all external calls behind adapter interfaces
(`ErpAdapter`, `KnowledgeAdapter`, `CalendarAdapter`) with no-op/stub implementations in the
MVP. Business logic depends on the interface.

---

## 8. Environments

- **Local:** docker-compose brings up Postgres, Redis, MinIO, API, workers, frontend. Gmail
  ingestion points at one test mailbox.
- **Staging:** real (limited) mailbox scope; full pipeline; used for the Phase 1 acceptance
  tests in `02` §9.
- **Production:** full mailbox scope after the governance sign-off in `00` §8.

---

## 9. What this architecture deliberately excludes (for now)

Microservices (one API + workers is enough) · Kubernetes (compose/single-host is enough for
MVP scale) · a separate vector database · a message bus beyond Redis · GraphQL (REST is
sufficient) · a separate BI stack. Add any of these only when a measured need appears.
