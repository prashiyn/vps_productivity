---
name: wct-gmail-workspace
description: Implements and configures Google Workspace Gmail access via domain-wide delegation and config/credentials.json. Use when building Gmail ingestion, service-account auth, mailbox impersonation, or Slice 2 of the WCT MVP.
---

# Gmail Workspace Integration

## Credentials location

- Place the Google **service account** JSON at: `config/credentials.json`
- Never commit this file. Example shape only: `config/credentials.json.example`
- Point app config at this path via env, e.g. `GOOGLE_APPLICATION_CREDENTIALS=config/credentials.json` or `GMAIL_CREDENTIALS_PATH`.

## Access model (MVP)

- **Domain-wide delegation** — service account impersonates configured Workspace user mailboxes.
- Scope: **`https://www.googleapis.com/auth/gmail.readonly`** only until Phase 5.
- Which mailboxes to impersonate = Masters/Admin / env config (honour `00` §8 governance).

## Cross-mailbox de-duplication

Gmail `id` / `threadId` are **per mailbox**. Same delivery in many inboxes → one canonical message.

1. Normalize RFC 5322 `Message-ID` → `rfc_message_id` (strip `<>`, lowercase).
2. Upsert `raw_email` on `rfc_message_id` (or `fallback_hash` if header missing).
3. Always insert `raw_email_mailbox` for `(mailbox, gmail_message_id)` — sighting only if canonical already exists.
4. Thread: derive `rfc_thread_key` from `References` + `In-Reply-To` + `Message-ID`; map mailbox `gmail_thread_id` via `email_thread_gmail_ref`.
5. Manual forward: try `X-Original-Message-ID` / `X-Forwarded-Message-Id` / attached `message/rfc822`.
6. Classify / create object **once** per canonical `raw_email` (Slice 3) — never on duplicate sightings.

## Implementation pattern

1. Adapter behind an interface under `integrations/gmail/` (see `04` §7).
2. Celery `gmail_ingest` (beat every N min): incremental pull per mailbox (`historyId`), never full re-scan by default.
3. Persist sightings + canonicalize as above.
4. Attachments → object store → `document` rows on **first** sighting only; OCR async.
5. Pre-AI filter (labels/senders/domains) **before** LLM spend.
6. Do **not** classify in Slice 2 — classification is Slice 3.

## Safety

- Do not log full email bodies at info level in production paths; prefer ids + mailbox + subject.
- Never print `credentials.json` contents.
- Personal/irrelevant mail → filter or `ignored`; never create business objects for `PERSONAL/IRRELEVANT`.

## References

- Spec: `/docs/06` §2–§3, `/docs/04` §5
- Schema: `/docs/05` §7 `raw_email`, `raw_email_mailbox`, `email_thread`, `email_thread_gmail_ref`
