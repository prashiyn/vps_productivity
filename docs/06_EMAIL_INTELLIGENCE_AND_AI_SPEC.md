# 06 — Email Intelligence & AI Specification

How raw communication becomes structured, owned business objects — and the exact AI
contracts. **Governing rule (from `04` §2): the LLM emits structured output; the application
layer validates and persists. The LLM never writes to the database.**

**Depends on:** `01` (domain), `04` (architecture), `05` (schema).

---

## 1. Pipeline overview

```
Gmail (server-side, N mailboxes)
  → 1. Fetch          (Celery beat, Redis lock; bootstrap or history per mailbox)
  → 2. Sighting       (raw_email_mailbox unique on mailbox + gmail_message_id)
  → 3. Canonicalize   (raw_email unique on rfc_message_id; race-safe; sighting-only if known)
  → 4. Thread rebuild (email_thread by rfc_thread_key; race-safe upsert)
  → 5. Bodies+files   (body_text from plain or HTML→text; first sighting → MinIO documents)
  → 6. Identity       (sender/recipients → organization/contact resolution)
  → 7. Classify       (AIService.classify → category + confidence)  ← once per canonical
  → 8. Extract        (AIService.extract → structured JSON)
  → 9. Apply          (application layer: create/update business_object, gated by confidence)
  → 10. Activity+audit (EMAIL_RECEIVED activity; ai_extraction rows)
  → 11. Route         (routing_rule → suggested owner/priority; then an
                      owner-assignment rule fills an empty owner from the
                      classifier label, e.g. FINANCE_ACCOUNTS → accounts.
                      Saving a rule also fills existing unowned objects
                      in that category.)
  → 12. Surface       (Triage / Work List / Control Tower / Thread)
```

Steps 7–9 obey the confidence gate in §6. Steps 1–6 are deterministic; only 7–8 call the
LLM. Duplicate mailbox copies of the same `rfc_message_id` **never** re-classify or create a
second business object.

---

## 2. Gmail access (server-side)

- **Mechanism:** Google Workspace **domain-wide delegation** with a service account, scoped
  to `gmail.readonly` for the MVP (read-only — no send until Phase 5). Impersonated
  mailboxes come from env `GMAIL_MAILBOXES` (comma-separated); Admin may also list
  assignable owners who are not scraped inboxes (`02` Screen 6 / `05` §7b).
- **Incremental fetch:** per mailbox, use Gmail `historyId` when `mailbox_sync_state` has a
  cursor; otherwise **bootstrap** with `GMAIL_BOOTSTRAP_QUERY` (default `newer_than:365d`,
  includes Sent). Never full re-scan once the cursor is set.
- **Cursor safety:** advance `history_id` only after a clean ingest pass for that mailbox.
  Per-message failures leave the cursor unchanged so IDs are retried. Overlapping beat runs
  are serialized with a Redis lock. `reset_mailbox_sync` clears the cursor to force
  re-bootstrap when healing gaps (e.g. after unique-constraint races under concurrency).
- **Two-level identity:**
  - Per mailbox: `gmail_message_id` / `gmail_thread_id` (Gmail API) — fetch cursor +
    `raw_email_mailbox` / `email_thread_gmail_ref`.
  - Cross-mailbox: normalized RFC 5322 `Message-ID` → `rfc_message_id` on canonical
    `raw_email`. Conversation key `rfc_thread_key` from `References` + `In-Reply-To` +
    `Message-ID` (root / sorted id-set).
- **Sightings:** same delivery in many inboxes (CC, Bcc, auto-forward preserving headers) →
  extra `raw_email_mailbox` row only; body/attachments stored on first sighting. Concurrent
  inserts that hit unique constraints must reconcile as sightings (not hard errors).
- **Bodies:** store `body_html` when present; set `body_text` from `text/plain`, or **derive
  plain text from HTML** when plain is missing/whitespace. Classification, extraction, and
  Triage message panes use `body_text`. Empty HTML shells remain empty.
- **Replies:** new `rfc_message_id`, overlapping References → same `email_thread`; attach to
  the existing object and set the follow-up tag. Follow-up is not a classification.
- **Manual forwards** (new Message-ID): recover original via `X-Original-Message-ID` /
  `X-Forwarded-Message-Id` / attached `message/rfc822` when present; else treat as new.
- **Filtering before AI:** drop obvious non-business mail (personal, newsletters, spam
  labels) with cheap rules *before* spending an LLM call — configurable allow/deny by label,
  sender, domain.

---

## 3. Entity resolution (deterministic, before the LLM)

Resolve sender/recipients to `organization` + `contact` in this order; stop at first
confident hit:

1. **Domain match** — sender domain ∈ `organization.email_domains` → high confidence.
2. **Exact email** — sender ∈ `contact.email_addresses`.
3. **Fuzzy name** — `pg_trgm` similarity on `organization.legal_name`/`aliases` and
   `contact.full_name` → surfaced as a *suggestion*, not auto-applied.
4. **No match** → object is created with `organization_id = NULL` and Triage shows a
   **"Match existing / Create new"** step. On confirm, write the domain/email/alias back so
   the masters learn.

Do **not** build ML entity clustering for MVP. The suggest-and-confirm loop trains the
masters organically.

---

## 4. Classification

### Taxonomy (maps to `object_type`; some categories are informational only)

```
RFQ                    → rfq
INQUIRY                → rfq (early commercial interest / soft quote ask)
SERVICE_REQUEST        → service_request
SUPPLIER_QUOTATION     → supplier_quote
SUPPLIER_COMMUNICATION → information (supplier-tagged) or existing supplier_quote thread
CUSTOMER_COMMUNICATION → attaches to existing object, or information
MEETING                → meeting
EVENT / EXHIBITION     → event
INFORMATION            → information
PUBLICATIONS           → information (industry magazines / newsletters / journals)
INVOICE / FINANCE_ACCOUNTS / COMMERCIAL → finance_accounts
PURCHASE               → purchase
PURCHASE_ORDER         → purchase_order
ENGINEERING / PROJECT  → engineering
COMPLAINT              → service_request (flagged)
INTERNAL               → usually ignored or information
PERSONAL / IRRELEVANT  → ignored (never an object; AI may emit)
IGNORE                 → ignored (never an object; **manual only** — human dismiss)
DUBIOUS                → information (**manual only** — parks uncertain mail for review)
UNKNOWN                → Needs Review
```

Category-first identity: denormalize `primary_category` + `summary_family` on
`business_object`; Work List / Thread show the classifier label as the primary type
signal. Codes: `PO-` / `PUR-` / `INV-` / `FIN-` / `ENG-` from category or engine type.
Promoted types (`purchase_order`, `purchase`, `finance_accounts`, `engineering`) are
actionable (Unowned / Control Tower).


`IGNORE` and `DUBIOUS` are not classifier outputs. Operators assign them in Triage /
Work List. `IGNORE` permanently drops an email and its Gmail/object chain from Triage,
Work, and My Work (`processing_state=ignored`, linked BO cancelled). `DUBIOUS` keeps the
object in the Work List under the **Dubious** tab for human follow-up. AI must use
`PERSONAL` / `IRRELEVANT` when auto-dismissing, or `UNKNOWN` when unsure; model
`IGNORE` / `DUBIOUS` are remapped to `UNKNOWN`.

Work List type tabs group categories, not object types: Quotations=`RFQ`+`INQUIRY`;
Service=`SERVICE_REQUEST`+`COMPLAINT`; Suppliers=`SUPPLIER_QUOTATION`+`SUPPLIER_COMMUNICATION`+`PURCHASE`;
Customer=`CUSTOMER_COMMUNICATION`+`COMMERCIAL`; Finance / Accounts=`FINANCE_ACCOUNTS`+`INVOICE`;
Purchase Orders=`PURCHASE_ORDER`;
Project Mgmt=`PROJECT`+`ENGINEERING`;
Meetings & Events=`MEETING`+`EVENT`+`EXHIBITION`; Publications=`PUBLICATIONS`;
Information=`INFORMATION`+`INTERNAL`; Dubious=`DUBIOUS`.
Follow-up is a tag on any item, not a category. Additional operator tags
(e.g. Strategic, Prospect) are admin-managed (`operator_label` kind=tag) and
assigned on the object; they do not affect classification. Manual categories
beyond the AI taxonomy are admin-managed (`operator_label` kind=category) and
appear in Triage/Work classify dropdowns.


Classification is **probabilistic** — the model returns a ranked distribution, not a single
label. The top label + its confidence drive the gate in §6.

---

## 5. The `AIService` abstraction

One interface. Implementation routes through **LiteLLM**; per-task model selection lives in
`config/llm_config.yml` (no secrets — API keys stay in `.env`). Business code depends only
on the interface, never on a vendor SDK or LiteLLM directly outside `ai/`.

```python
class AIService(Protocol):
    def classify(self, email: EmailContext) -> ClassificationResult: ...
    def extract(self, email: EmailContext, category: str) -> ExtractionResult: ...
    def summarize(self, thread: ThreadContext) -> str: ...
    def parse_enrichment(self, obj: ObjectContext, text: str) -> EnrichmentResult: ...
    def extract_commitments(self, thread: ThreadContext) -> list[Commitment]: ...  # Phase 2
```

All methods:
- Take structured context, return **validated Pydantic models** (parse-or-fail; a malformed
  model response is an error routed to Needs Review, never a silent bad write).
- Record `model_ref` for provenance (include the LiteLLM model id from `llm_config.yml`).
- Are called only from workers, never from the request path.
- Use cheaper/faster models for classify/summarize and stronger models for extract /
  enrichment via task → model mapping in config.

---

## 6. Confidence gating

| Classification confidence | Action |
|---------------------------|--------|
| `> 0.95` | Auto-create the object; show in Triage **pre-confirmed** (light review) |
| `0.80 – 0.95` | Create as **suggested**; requires human confirm in Triage |
| `< 0.80` | **Needs Review** queue; human classifies |

**Classification nudge rules** (Admin): when the AI category already matches a rule, confidence
is ≥ the rule’s `min_confidence` (often `0.80`), and the email was seen in the rule’s mailbox
(e.g. `accounts@…` + `FINANCE_ACCOUNTS`), the gate is promoted **Suggested → Pre-confirmed**.
Rules corroborate; they never invent or override the classifier label. Triage bucketing
re-checks active rules so existing Suggested backlog moves without reclassify.

Per-**field** extraction also carries confidence (stored in `ai_extraction`). A field below
threshold is shown as a suggestion in the Thread, not written as fact. Thresholds are config
values, tunable as accuracy is measured. Nothing the AI produces becomes the record of
truth without either clearing the auto threshold, a matching classification rule, or a human
confirming it.

---

## 7. Structured output contracts (JSON)

### 7.1 Classification

```json
{
  "primary_category": "RFQ",
  "confidence": 0.96,
  "distribution": [
    {"category": "RFQ", "score": 0.96},
    {"category": "CUSTOMER_COMMUNICATION", "score": 0.03},
    {"category": "INFORMATION", "score": 0.01}
  ],
  "is_reply_to_existing": false,
  "reasoning_brief": "Explicit request to quote an automated cleaning system with drawing attached."
}
```

### 7.2 Extraction (RFQ example)

```json
{
  "organization_name": "ABC Engineering",
  "contact_name": "Mr Rao",
  "intent": "request_for_quotation",
  "priority": "high",
  "deadline": {"value": "2026-09-18", "explicit": true},
  "product_requested": "Automated parts cleaning system",
  "requested_actions": ["prepare quotation"],
  "missing_information": ["tank dimensions", "throughput requirement"],
  "estimated_value": null,
  "attachments_referenced": ["revised drawing"],
  "field_confidences": {
    "organization_name": 0.99,
    "deadline": 0.91,
    "priority": 0.78,
    "product_requested": 0.95
  }
}
```

**Deadline handling:** `explicit: true` for "submit by 18 Sep"; `explicit: false` for
"customer expects an urgent response" — the latter sets `due_is_inferred = true` and is
labelled as inferred in the UI.

### 7.3 Enrichment parse (natural-language note → structure)

Input: object context + free text ("Spoke to Mr Rao — 16 hrs/day, max part 450×300×200,
quote by Friday").

```json
{
  "activity_type": "verbal_conversation",
  "summary": "Call with Mr Rao (ABC) re operating profile and quote timing.",
  "field_updates": [
    {"field": "technical_requirements", "value": "16 hrs/day; max component 450×300×200 mm", "confidence": 0.9},
    {"field": "quotation_deadline", "value": "2026-09-18", "confidence": 0.85}
  ],
  "suggested_tasks": [
    {"title": "Prepare automatic-loading concept"},
    {"title": "Update quotation scope"}
  ],
  "commitments": [
    {"party": "vps", "text": "Send quotation", "due": "2026-09-18"}
  ]
}
```

The application appends the activity with `original_text` verbatim, then applies confirmed
field updates and tasks. **Nothing is applied without the user's confirm** in the MVP.

---

## 8. Prompt templates (starting points — version them in `/ai/prompts`)

Keep prompts in files, not inline in code, so they can be iterated and A/B tested.

**Classifier (system):**
> You classify inbound business emails for a precision-cleaning equipment manufacturer (VPS).
> Return ONLY JSON matching the ClassificationResult schema — no prose, no markdown.
> Categories: [list]. Base the decision on intent, not keywords. If genuinely unclear,
> return UNKNOWN with low confidence. Include a probability distribution that sums to ~1.0.

**Extractor (system):**
> Extract structured fields from this {{category}} email for VPS. Return ONLY JSON matching
> the {{Category}}Extraction schema. Distinguish EXPLICIT deadlines (a stated date/day) from
> INFERRED urgency. Never invent values — use null and add the field to missing_information
> if absent. Provide a confidence (0–1) for each extracted field.

**Summariser (system):**
> Summarise this business thread in ≤5 sentences for a busy manager: what happened, current
> status, and what must happen next. Plain text.

**Enrichment parser (system):**
> A VPS user logged a conversation about {{object_code}}. Convert it to JSON matching the
> EnrichmentResult schema: an activity summary, proposed field updates with confidence,
> suggested tasks, and any commitments (who owes what by when). Preserve meaning; do not
> fabricate.

All templates receive minimal necessary context (email/thread text, object fields, org
name) — never the whole database.

---

## 9. Attachment processing

`extract → hash → dedupe → store → OCR/text-extract (async) → classify doc → attach to
object`. Text/PDF via a parser; scanned images/PDFs via OCR. Store `extracted_text` on
`document` for search and future Knowledge System push (`knowledge_candidate`).

---

## 10. Human-in-the-loop & learning

- Every Triage decision writes a `classification_feedback` row (predicted vs. corrected, or
  rejected).
- Repeated owner assignments for a pattern → prompt the admin to codify a `routing_rule`.
- MVP does **not** retrain a model; it accumulates labelled feedback and uses explicit rules.
  Learned/automatic routing is a Phase-4+ refinement built on this data.

---

## 11. Failure & safety behaviour

- LLM error / invalid JSON → mark `raw_email.processing_state = 'error'`, route to Needs
  Review, alert the ingestion dashboard. Never drop a message silently.
- LLM output that fails Pydantic validation is treated as an error, not applied.
- Rate-limit and back off on the provider; queue depth is observable.
- All AI output is attributable (`model_ref`) and reversible (audit_log).
- **Ingest uniqueness races** (same Message-ID / thread key under concurrency) → reconcile
  to an existing canonical row + mailbox sighting; do **not** advance that mailbox's
  `history_id` if any message in the pass still failed after retry. Heal remaining gaps by
  clearing sync state and re-bootstrapping (`reset_mailbox_sync`).

---

## 12. What is explicitly NOT in the AI scope for MVP

Drafting or sending replies (Phase 5) · autonomous field mutation without confirm (Phase 6) ·
free-form copilot Q&A (Phase 4 — MVP ships only the fixed structured queries in `02`
Screen 7) · commitment-extraction UI (Phase 2; schema and contract exist now) · voice
transcription (post-MVP).
