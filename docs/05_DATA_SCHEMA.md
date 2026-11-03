# 05 — Data Schema (PostgreSQL)

Concrete schema translating `01_DOMAIN_MODEL.md` to PostgreSQL 16. Written as DDL Cursor can
adapt into SQLAlchemy models + Alembic migrations. Conventions:

- Primary keys: `uuid` (`gen_random_uuid()`), plus a human-readable `code` on business
  objects (e.g. `RFQ-2026-00427`).
- Timestamps: `timestamptz`, `created_at` / `updated_at` on every table.
- Soft references to flexible data: `jsonb`.
- Money: `numeric(16,2)`; currency `text` default `'INR'`.
- All enums are Postgres `enum` types (listed first).
- Indexes chosen to serve the Work List presets and derived states in `02` §Screen 2.

> Frappe is not used. This is the source of truth for the MVP.

---

## 1. Extensions & enums

```sql
CREATE EXTENSION IF NOT EXISTS "pgcrypto";   -- gen_random_uuid()
CREATE EXTENSION IF NOT EXISTS "vector";     -- pgvector (Phase 4 hybrid retrieval)
CREATE EXTENSION IF NOT EXISTS "pg_trgm";    -- fuzzy name matching for entity resolution

CREATE TYPE object_type AS ENUM (
  'rfq','service_request','supplier_quote','meeting','event','information','task'
);

CREATE TYPE universal_status AS ENUM (
  'new','triage','assigned','in_progress',
  'waiting_internal','waiting_external',
  'ready_for_review','ready_to_send','completed','cancelled'
);

CREATE TYPE priority AS ENUM ('low','medium','high','critical');

CREATE TYPE org_type AS ENUM ('customer','supplier','both','other');

CREATE TYPE user_role AS ENUM ('admin','manager','member');

CREATE TYPE source_type AS ENUM ('gmail','calendar','upload','manual','system');

CREATE TYPE activity_type AS ENUM (
  'email_received','email_sent','phone_call','meeting','verbal_conversation','note',
  'document_uploaded','status_change','owner_change','priority_change','due_change',
  'task_created','task_completed','comment','ai_action'
);

CREATE TYPE task_status AS ENUM ('open','in_progress','blocked','done','cancelled');

CREATE TYPE triage_state AS ENUM ('pending','accepted','rejected','needs_review');

CREATE TYPE commitment_party AS ENUM ('vps','customer','supplier');
```

---

## 2. Identity & masters

```sql
CREATE TABLE app_user (
  id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  email        text UNIQUE NOT NULL,
  full_name    text NOT NULL,
  role         user_role NOT NULL DEFAULT 'member',
  is_active    boolean NOT NULL DEFAULT true,
  created_at   timestamptz NOT NULL DEFAULT now(),
  updated_at   timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE team (
  id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  name         text NOT NULL,
  lead_user_id uuid REFERENCES app_user(id),
  created_at   timestamptz NOT NULL DEFAULT now(),
  updated_at   timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE team_member (
  team_id uuid REFERENCES team(id) ON DELETE CASCADE,
  user_id uuid REFERENCES app_user(id) ON DELETE CASCADE,
  PRIMARY KEY (team_id, user_id)
);

CREATE TABLE organization (
  id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_type      org_type NOT NULL DEFAULT 'customer',
  legal_name    text NOT NULL,
  aliases       jsonb NOT NULL DEFAULT '[]',       -- ["ABC Engg","ABC Engineering"]
  email_domains jsonb NOT NULL DEFAULT '[]',       -- ["abcengg.com"] — strong match signal
  industry      text,
  location      text,
  created_at    timestamptz NOT NULL DEFAULT now(),
  updated_at    timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX idx_org_legal_name_trgm ON organization USING gin (legal_name gin_trgm_ops);
CREATE INDEX idx_org_email_domains   ON organization USING gin (email_domains);

CREATE TABLE contact (
  id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  organization_id uuid REFERENCES organization(id) ON DELETE SET NULL,
  full_name       text NOT NULL,
  email_addresses jsonb NOT NULL DEFAULT '[]',
  phone_numbers   jsonb NOT NULL DEFAULT '[]',
  role            text,
  created_at      timestamptz NOT NULL DEFAULT now(),
  updated_at      timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX idx_contact_org   ON contact(organization_id);
CREATE INDEX idx_contact_email ON contact USING gin (email_addresses);
CREATE INDEX idx_contact_name_trgm ON contact USING gin (full_name gin_trgm_ops);
```

---

## 3. The common Business Object engine

```sql
CREATE TABLE business_object (
  id                 uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  code               text UNIQUE NOT NULL,          -- RFQ-2026-00427
  object_type        object_type NOT NULL,
  title              text NOT NULL,
  description        text,

  organization_id    uuid REFERENCES organization(id) ON DELETE SET NULL,
  primary_contact_id uuid REFERENCES contact(id) ON DELETE SET NULL,

  owner_id           uuid REFERENCES assignee(id) ON DELETE SET NULL,  -- NULL => Unowned
  team_id            uuid REFERENCES team(id) ON DELETE SET NULL,

  priority           priority NOT NULL DEFAULT 'medium',
  status             universal_status NOT NULL DEFAULT 'new',
  type_status        text,                          -- object-specific sub-status overlay

  next_action           text,
  next_action_owner_id  uuid REFERENCES app_user(id) ON DELETE SET NULL,
  due_at                timestamptz,
  due_is_inferred       boolean NOT NULL DEFAULT false,

  source_type_val    source_type NOT NULL DEFAULT 'manual',
  source_ref         text,                          -- gmail message-id / event id / file id

  ai_summary         text,
  ai_confidence      numeric(4,3),                  -- 0.000–1.000 (classification)
  is_at_risk         boolean NOT NULL DEFAULT false,

  estimated_value    numeric(16,2),
  currency           text NOT NULL DEFAULT 'INR',

  created_at         timestamptz NOT NULL DEFAULT now(),
  updated_at         timestamptz NOT NULL DEFAULT now(),
  completed_at       timestamptz
);

CREATE INDEX idx_bo_type        ON business_object(object_type);
CREATE INDEX idx_bo_status      ON business_object(status);
CREATE INDEX idx_bo_owner       ON business_object(owner_id);
CREATE INDEX idx_bo_org         ON business_object(organization_id);
CREATE INDEX idx_bo_due         ON business_object(due_at);
CREATE INDEX idx_bo_at_risk     ON business_object(is_at_risk) WHERE is_at_risk = true;
CREATE INDEX idx_bo_unowned     ON business_object(id) WHERE owner_id IS NULL
                                   AND status NOT IN ('completed','cancelled');
-- Owner-assignment backfill and the unowned queue, by classifier label.
CREATE INDEX idx_bo_unowned_category ON business_object(primary_category)
                                   WHERE owner_id IS NULL;
-- full-text over title + description + ai_summary (search + Ask VPS)
ALTER TABLE business_object ADD COLUMN search_tsv tsvector
  GENERATED ALWAYS AS (
    to_tsvector('simple',
      coalesce(title,'') || ' ' || coalesce(description,'') || ' ' || coalesce(ai_summary,''))
  ) STORED;
CREATE INDEX idx_bo_search ON business_object USING gin (search_tsv);
```

### Object-to-object relationships

```sql
CREATE TABLE object_relationship (
  from_object_id uuid REFERENCES business_object(id) ON DELETE CASCADE,
  to_object_id   uuid REFERENCES business_object(id) ON DELETE CASCADE,
  relation       text NOT NULL DEFAULT 'related',   -- related | supplier_quote_for | meeting_for | ...
  PRIMARY KEY (from_object_id, to_object_id, relation)
);
```

### People on an object (customer-side + VPS-side)

```sql
CREATE TABLE object_person (
  object_id  uuid REFERENCES business_object(id) ON DELETE CASCADE,
  contact_id uuid REFERENCES contact(id) ON DELETE CASCADE,
  user_id    uuid REFERENCES app_user(id) ON DELETE CASCADE,
  role       text,     -- 'customer_contact' | 'contributor' | 'approver' | 'observer'
  CHECK (contact_id IS NOT NULL OR user_id IS NOT NULL)
);
```

---

## 4. Type-specific detail tables (one row per object, keyed to it)

```sql
CREATE TABLE rfq_details (
  object_id             uuid PRIMARY KEY REFERENCES business_object(id) ON DELETE CASCADE,
  product_requested     text,
  technical_requirements text,
  quotation_deadline    timestamptz,
  quotation_value       numeric(16,2),
  quotation_sent_at     timestamptz,
  win_status            text DEFAULT 'open',        -- open|won|lost|no_bid
  missing_information   jsonb NOT NULL DEFAULT '[]'
);

CREATE TABLE service_details (
  object_id            uuid PRIMARY KEY REFERENCES business_object(id) ON DELETE CASCADE,
  machine              text,
  serial_number        text,
  problem_description  text,
  reported_at          timestamptz,
  engineer_id          uuid REFERENCES app_user(id),
  promised_response_at timestamptz,
  promised_resolution_at timestamptz,
  parts_required       jsonb NOT NULL DEFAULT '[]',
  site_visit_required  boolean NOT NULL DEFAULT false,
  resolution_notes     text
);

CREATE TABLE supplier_quote_details (
  object_id           uuid PRIMARY KEY REFERENCES business_object(id) ON DELETE CASCADE,
  item_or_service     text,
  for_object_id       uuid REFERENCES business_object(id) ON DELETE SET NULL,
  quoted_price        numeric(16,2),
  lead_time_days      integer,
  validity_until      date,
  payment_terms       text,
  technical_deviations text,
  previous_price      numeric(16,2),
  review_state        text DEFAULT 'pending'        -- pending|technical_review|commercial_review|accepted|rejected
);

CREATE TABLE meeting_details (
  object_id         uuid PRIMARY KEY REFERENCES business_object(id) ON DELETE CASCADE,
  scheduled_at      timestamptz,
  duration_minutes  integer,
  location_or_link  text,
  purpose           text,
  agenda            text,
  calendar_event_ref text,
  participants      jsonb NOT NULL DEFAULT '[]',
  minutes           text,
  decisions         jsonb NOT NULL DEFAULT '[]',
  for_object_id     uuid REFERENCES business_object(id) ON DELETE SET NULL
);

CREATE TABLE event_details (
  object_id        uuid PRIMARY KEY REFERENCES business_object(id) ON DELETE CASCADE,
  event_kind       text,     -- exhibition|conference|customer_visit|supplier_visit|webinar|industry_event|other
  starts_at        timestamptz,
  ends_at          timestamptz,
  venue            text,
  attending_users  jsonb NOT NULL DEFAULT '[]',
  expected_leads   jsonb NOT NULL DEFAULT '[]',
  follow_up_required boolean NOT NULL DEFAULT false
);

CREATE TABLE information_details (
  object_id          uuid PRIMARY KEY REFERENCES business_object(id) ON DELETE CASCADE,
  topic              text,
  info_type          text,   -- standard|catalogue|specification|technical_paper|announcement|other
  tags               jsonb NOT NULL DEFAULT '[]',
  knowledge_candidate boolean NOT NULL DEFAULT false
);

CREATE TABLE task_details (
  object_id          uuid PRIMARY KEY REFERENCES business_object(id) ON DELETE CASCADE,
  parent_object_id   uuid REFERENCES business_object(id) ON DELETE SET NULL,
  assignee_id        uuid REFERENCES app_user(id),
  task_status        task_status NOT NULL DEFAULT 'open',
  blocked_reason     text,
  dependency_task_ids jsonb NOT NULL DEFAULT '[]'
);
CREATE INDEX idx_task_parent   ON task_details(parent_object_id);
CREATE INDEX idx_task_assignee ON task_details(assignee_id);
CREATE INDEX idx_task_status    ON task_details(task_status);
```

> Note: standalone tasks are also `business_object` rows with `object_type='task'`, so they
> appear in the Work List and My Work uniformly.

---

## 5. Activities (the thread), documents, commitments

```sql
CREATE TABLE activity (
  id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  object_id         uuid NOT NULL REFERENCES business_object(id) ON DELETE CASCADE,
  occurred_at       timestamptz NOT NULL DEFAULT now(),
  user_id           uuid REFERENCES app_user(id),      -- NULL => system/ingested
  activity_type     activity_type NOT NULL,
  source_type_val   source_type NOT NULL DEFAULT 'manual',
  source_ref        text,
  description       text,
  original_text     text,          -- verbatim user input for notes/calls (never lossy)
  ai_interpretation jsonb,         -- structured extraction derived from this activity
  changes           jsonb,         -- {field, old, new} for state changes
  attachments       jsonb NOT NULL DEFAULT '[]',
  created_at        timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX idx_activity_object ON activity(object_id, occurred_at DESC);
CREATE INDEX idx_activity_type   ON activity(activity_type);

CREATE TABLE document (
  id                 uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  object_id          uuid REFERENCES business_object(id) ON DELETE CASCADE,
  filename           text NOT NULL,
  content_hash       text,          -- dedupe identical files
  mime_type          text,
  storage_ref        text NOT NULL, -- object-store key
  extracted_text     text,          -- OCR / text extraction (async)
  doc_classification text,
  entities           jsonb NOT NULL DEFAULT '[]',
  knowledge_candidate boolean NOT NULL DEFAULT false,
  created_at         timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX idx_document_object ON document(object_id);
CREATE INDEX idx_document_hash   ON document(content_hash);

-- Data model exists from MVP; extraction UI arrives in Phase 2
CREATE TABLE commitment (
  id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  object_id         uuid NOT NULL REFERENCES business_object(id) ON DELETE CASCADE,
  party             commitment_party NOT NULL,   -- vps | customer | supplier
  text              text NOT NULL,
  due_at            timestamptz,
  status            text NOT NULL DEFAULT 'open', -- open|met|missed|cancelled
  source_activity_id uuid REFERENCES activity(id) ON DELETE SET NULL,
  created_at        timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX idx_commitment_object ON commitment(object_id);
CREATE INDEX idx_commitment_status ON commitment(status);
```

---

## 6. AI provenance, feedback, routing

```sql
CREATE TABLE ai_extraction (
  id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  object_id    uuid REFERENCES business_object(id) ON DELETE CASCADE,
  activity_id  uuid REFERENCES activity(id) ON DELETE SET NULL,
  field        text NOT NULL,          -- which object field this populates
  value        jsonb NOT NULL,
  confidence   numeric(4,3) NOT NULL,
  confirmed_by uuid REFERENCES app_user(id),  -- NULL until a human confirms
  model_ref    text,                   -- provider/model/version
  created_at   timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX idx_aiextraction_object ON ai_extraction(object_id);

-- Every Triage correction is training signal
CREATE TABLE classification_feedback (
  id                 uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  raw_email_id       uuid,                 -- FK added in §7
  predicted_type     object_type,
  predicted_conf     numeric(4,3),
  corrected_type     object_type,          -- NULL if rejected as non-business
  rejected           boolean NOT NULL DEFAULT false,
  corrected_by       uuid REFERENCES app_user(id),
  created_at         timestamptz NOT NULL DEFAULT now()
);

-- Explicit routing rules (learned routing is a later refinement)
CREATE TABLE routing_rule (
  id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  name          text NOT NULL,
  match_type    object_type,              -- applies to this object type
  match_keywords jsonb NOT NULL DEFAULT '[]',   -- e.g. ["cleaning","ultrasonic"]
  match_domain  text,                     -- e.g. sender domain
  set_owner_id  uuid REFERENCES assignee(id),
  set_team_id   uuid REFERENCES team(id),
  set_priority  priority,
  is_active     boolean NOT NULL DEFAULT true,
  created_at    timestamptz NOT NULL DEFAULT now()
);
```

---

## 7. Ingestion staging (raw email is kept; the object is the master, not this)

**Cross-mailbox identity:** Gmail `id` / `threadId` are **per mailbox**. The same delivery
appearing in multiple Workspace inboxes (CC, Bcc, auto-forward) must de-dupe on the RFC 5322
`Message-ID` header (`rfc_message_id`). Conversation chains use `References` / `In-Reply-To`
to derive `rfc_thread_key`. Classify / create a business object **once per canonical
`raw_email`**; later mailbox copies are **sightings** only.

```sql
CREATE TABLE email_thread (
  id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  rfc_thread_key  text UNIQUE NOT NULL,       -- cross-mailbox conversation key
  subject         text,
  first_seen_at   timestamptz NOT NULL DEFAULT now(),
  last_msg_at     timestamptz
);

-- Maps each mailbox's Gmail threadId → our canonical email_thread
CREATE TABLE email_thread_gmail_ref (
  id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  thread_id       uuid NOT NULL REFERENCES email_thread(id) ON DELETE CASCADE,
  mailbox         text NOT NULL,
  gmail_thread_id text NOT NULL,
  UNIQUE (mailbox, gmail_thread_id)
);
CREATE INDEX idx_et_gmail_ref_thread ON email_thread_gmail_ref(thread_id);

CREATE TABLE raw_email (
  id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  rfc_message_id   text UNIQUE,               -- normalized Message-ID (strip <>, lower); NULL only if missing
  fallback_hash    text UNIQUE,               -- sha256(from|date|subject|body_prefix) when rfc_message_id NULL
  thread_id        uuid REFERENCES email_thread(id) ON DELETE SET NULL,
  from_email       text,
  to_emails        jsonb NOT NULL DEFAULT '[]',
  cc_emails        jsonb NOT NULL DEFAULT '[]',
  subject          text,
  body_text        text,                      -- plain text for AI/UI; derived from body_html when plain empty
  body_html        text,
  received_at      timestamptz,
  raw_headers      jsonb,
  attachments      jsonb NOT NULL DEFAULT '[]', -- [{filename, mime, storage_ref, hash}]
  object_id        uuid REFERENCES business_object(id) ON DELETE SET NULL,
  processing_state text NOT NULL DEFAULT 'pending', -- pending|classified|linked|review|error|ignored
  triage_state     triage_state NOT NULL DEFAULT 'pending',
  first_mailbox    text,                      -- mailbox of first sighting (body stored then)
  created_at       timestamptz NOT NULL DEFAULT now(),
  CHECK (rfc_message_id IS NOT NULL OR fallback_hash IS NOT NULL)
);
CREATE INDEX idx_raw_email_state  ON raw_email(processing_state);
CREATE INDEX idx_raw_email_triage ON raw_email(triage_state);
CREATE INDEX idx_raw_email_object ON raw_email(object_id);
-- Work list "email since date" and per-object latest email. object_id was specified
-- above and was missing in the live database; the composite covers that lookup.
CREATE INDEX idx_raw_email_object_received ON raw_email(object_id, received_at)
  WHERE object_id IS NOT NULL;
CREATE INDEX idx_raw_email_received_object ON raw_email(received_at, object_id)
  WHERE received_at IS NOT NULL AND object_id IS NOT NULL;
-- Triage open queue, ordered by received_at (list + summary).
CREATE INDEX idx_raw_email_open_received ON raw_email(received_at DESC NULLS LAST)
  WHERE triage_state IN ('pending', 'needs_review')
    AND processing_state <> 'ignored';

-- Per-mailbox sightings of the same canonical message
CREATE TABLE raw_email_mailbox (
  id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  raw_email_id     uuid NOT NULL REFERENCES raw_email(id) ON DELETE CASCADE,
  mailbox          text NOT NULL,
  gmail_message_id text NOT NULL,
  gmail_thread_id  text,
  history_id       text,
  first_seen_at    timestamptz NOT NULL DEFAULT now(),
  UNIQUE (mailbox, gmail_message_id),
  UNIQUE (raw_email_id, mailbox)
);
CREATE INDEX idx_raw_email_mailbox_raw ON raw_email_mailbox(raw_email_id);

-- Per-mailbox Gmail history cursor for incremental fetch.
-- Advance history_id only after a clean ingest pass for that mailbox (no per-message
-- errors). NULL / missing row ⇒ next gmail_ingest bootstraps (list by bootstrap query).
-- Celery task reset_mailbox_sync clears rows to force re-bootstrap after gaps.
CREATE TABLE mailbox_sync_state (
  mailbox      text PRIMARY KEY,
  history_id   text,
  updated_at   timestamptz NOT NULL DEFAULT now()
);

ALTER TABLE classification_feedback
  ADD CONSTRAINT fk_feedback_raw_email
  FOREIGN KEY (raw_email_id) REFERENCES raw_email(id) ON DELETE SET NULL;
```

**Body text rule:** on ingest, if `text/plain` is missing or whitespace-only and `text/html`
is present, derive `body_text` via HTML→text (stdlib parser; skip script/style). Classify,
summarize, and Triage message views use `body_text` only. Truly empty HTML shells
(e.g. `<div><br></div>`) stay empty. A one-shot Celery `backfill_html_bodies` can refill
historical HTML-only rows and optionally force-reclassify eligible states.

**Concurrent upsert:** inserts into `email_thread`, `raw_email`, `raw_email_mailbox`, and
`email_thread_gmail_ref` must tolerate races (savepoint / `ON CONFLICT`) when the same
Message-ID is ingested from two mailboxes or overlapping worker runs — loser becomes a
sighting, not an error.

---

## 7b. Assignable owners (distinct from login users)

`app_user` is who can **log into** WCT. **Ownership** of work uses `assignee` (mailbox-
seeded local-parts + Admin-managed people). `business_object.owner_id` and
`routing_rule.set_owner_id` reference `assignee`, not `app_user`.

```sql
CREATE TABLE assignee (
  id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  name       text NOT NULL,
  email      text NOT NULL,                 -- stored lowercased; UNIQUE
  source     text NOT NULL DEFAULT 'manual', -- mailbox | manual
  is_active  boolean NOT NULL DEFAULT true,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT uq_assignee_email UNIQUE (email)
);
CREATE INDEX idx_assignee_active ON assignee(is_active);
```

**Sync rule:** `sync_mailbox_assignees` upserts from `GMAIL_MAILBOXES` + distinct
`raw_email_mailbox.mailbox`. If the email already exists (Admin-created `manual`), do
**not** insert a second row and do **not** error — only ensure active + normalized email;
preserve the Admin display name. Admin POST with an existing email updates that row
(upsert) instead of 409.

---

## 8. Audit & notifications

```sql
CREATE TABLE audit_log (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  entity      text NOT NULL,          -- 'business_object' | 'task_details' | ...
  entity_id   uuid NOT NULL,
  field       text NOT NULL,
  old_value   jsonb,
  new_value   jsonb,
  changed_by  uuid REFERENCES app_user(id),
  reason      text,
  changed_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX idx_audit_entity ON audit_log(entity, entity_id);

CREATE TABLE notification (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id     uuid NOT NULL REFERENCES app_user(id) ON DELETE CASCADE,
  kind        text NOT NULL,          -- 'critical' | 'digest' | ...
  title       text NOT NULL,
  body        text,
  object_id   uuid REFERENCES business_object(id) ON DELETE SET NULL,
  is_read     boolean NOT NULL DEFAULT false,
  created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX idx_notification_user ON notification(user_id, is_read);
```

---

## 9. Phase 4 — embeddings (create empty now, populate later)

```sql
CREATE TABLE object_embedding (
  object_id  uuid PRIMARY KEY REFERENCES business_object(id) ON DELETE CASCADE,
  embedding  vector(1536),          -- dimension per chosen model
  updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX idx_object_embedding ON object_embedding
  USING ivfflat (embedding vector_cosine_ops) WITH (lists = 100);
```

---

## 10. Derived states (computed in queries / a nightly job, not stored redundantly)

- **Overdue:** `due_at < now() AND status NOT IN ('completed','cancelled')`.
- **Waiting (external):** `status = 'waiting_external'`.
- **Needs attention:** `status IN ('assigned','in_progress','waiting_internal','ready_for_review','ready_to_send')`.
- **Unowned:** `owner_id IS NULL AND status NOT IN ('completed','cancelled')`.
- **At risk (`is_at_risk`):** set by a periodic job — overdue, OR no activity for N days on
  an active object, OR `waiting_external` beyond threshold, OR high-value RFQ near deadline
  with non-empty `rfq_details.missing_information`.

These power the Control Tower counts and Work List presets in `02`.

---

## 11. Seed data required for first run

`app_user` (real VPS users) · `team` + `team_member` · at least the known
`organization`/`contact` masters (or let Triage create them) · a code sequence per object
type for `business_object.code` (`RFQ-2026-#####`) · initial `routing_rule` rows.
