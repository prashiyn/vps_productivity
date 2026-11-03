"""Gmail message ingest — canonicalize raw_email + per-mailbox sightings."""

from __future__ import annotations

import base64
import hashlib
import logging
import uuid
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.activity import (
    Document,
    EmailThread,
    EmailThreadGmailRef,
    RawEmail,
    RawEmailMailbox,
)
from app.services import storage
from app.services.email_identity import (
    derive_rfc_thread_key,
    extract_address,
    extract_address_list,
    fallback_hash,
    header_map,
    resolve_rfc_message_id,
)
from app.services.email_body_clean import strip_noise_footers
from app.services.html_text import html_to_text
from app.services.pre_ai_filter import should_ignore_email

logger = logging.getLogger(__name__)


def _decode_b64(data: str | None) -> bytes:
    if not data:
        return b""
    pad = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + pad)


def _walk_parts(part: dict[str, Any] | None) -> list[dict[str, Any]]:
    if not part:
        return []
    parts = part.get("parts") or []
    if not parts:
        return [part]
    out: list[dict[str, Any]] = []
    for child in parts:
        out.extend(_walk_parts(child))
    return out


def _extract_bodies(payload: dict[str, Any] | None) -> tuple[str | None, str | None]:
    text_body: str | None = None
    html_body: str | None = None
    for part in _walk_parts(payload):
        mime = (part.get("mimeType") or "").lower()
        body = part.get("body") or {}
        if body.get("attachmentId"):
            continue
        raw = _decode_b64(body.get("data"))
        if not raw:
            continue
        try:
            decoded = raw.decode("utf-8", errors="replace")
        except Exception:
            continue
        if mime == "text/plain" and text_body is None:
            text_body = decoded
        elif mime == "text/html" and html_body is None:
            html_body = decoded
    # single-part message
    if text_body is None and html_body is None and payload:
        mime = (payload.get("mimeType") or "").lower()
        raw = _decode_b64((payload.get("body") or {}).get("data"))
        if raw:
            decoded = raw.decode("utf-8", errors="replace")
            if mime == "text/html":
                html_body = decoded
            else:
                text_body = decoded
    # Rare: MIME labeled plain (or unknown) but payload is HTML markup
    if (
        html_body is None
        and text_body
        and text_body.lstrip().startswith("<")
        and "<" in text_body
        and ">" in text_body
    ):
        html_body = text_body
        text_body = None

    if (not text_body or not str(text_body).strip()) and html_body:
        derived = html_to_text(html_body)
        if derived:
            text_body = derived
        elif text_body is not None and not str(text_body).strip():
            # Normalize whitespace-only plaintext so callers see empty consistently
            text_body = ""
    # Drop known signature promo (VAPOR Degreasing / Machine Maker) before store/AI.
    if text_body:
        text_body = strip_noise_footers(text_body) or ""
    if html_body:
        cleaned_html = strip_noise_footers(html_body)
        html_body = cleaned_html if cleaned_html else html_body
    return text_body, html_body


def _attachment_parts(payload: dict[str, Any] | None) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for part in _walk_parts(payload):
        body = part.get("body") or {}
        att_id = body.get("attachmentId")
        filename = part.get("filename") or ""
        if att_id and filename:
            out.append(part)
    return out


def _parse_received_at(headers: dict[str, str], gmail_msg: dict[str, Any]) -> datetime | None:
    date_hdr = headers.get("date")
    if date_hdr:
        try:
            dt = parsedate_to_datetime(date_hdr)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt
        except Exception:
            pass
    internal = gmail_msg.get("internalDate")
    if internal is not None:
        try:
            return datetime.fromtimestamp(int(internal) / 1000.0, tz=timezone.utc)
        except Exception:
            pass
    return None


def _touch_thread(
    thread: EmailThread,
    *,
    subject: str | None,
    received_at: datetime | None,
) -> EmailThread:
    if received_at and (thread.last_msg_at is None or received_at > thread.last_msg_at):
        thread.last_msg_at = received_at
    if subject and not thread.subject:
        thread.subject = subject
    return thread


def _ensure_gmail_ref(
    db: Session,
    *,
    thread: EmailThread,
    mailbox: str,
    gmail_thread_id: str | None,
) -> EmailThread:
    if not gmail_thread_id:
        return thread
    try:
        with db.begin_nested():
            db.add(
                EmailThreadGmailRef(
                    thread_id=thread.id,
                    mailbox=mailbox,
                    gmail_thread_id=gmail_thread_id,
                )
            )
            db.flush()
    except IntegrityError:
        existing_ref = db.execute(
            select(EmailThreadGmailRef).where(
                EmailThreadGmailRef.mailbox == mailbox,
                EmailThreadGmailRef.gmail_thread_id == gmail_thread_id,
            )
        ).scalar_one_or_none()
        if existing_ref is not None and existing_ref.thread_id != thread.id:
            canonical = db.get(EmailThread, existing_ref.thread_id)
            if canonical is not None:
                return canonical
    return thread


def _upsert_thread(
    db: Session,
    *,
    rfc_thread_key: str,
    subject: str | None,
    received_at: datetime | None,
    mailbox: str,
    gmail_thread_id: str | None,
    from_email: str | None = None,
) -> EmailThread:
    """Get-or-create EmailThread; safe under concurrent mailbox ingest.

    Prefer an existing Gmail conversation mapping when present. Resent/edited
    sends often get a new Message-ID (and no In-Reply-To) but share the same
    Gmail threadId — those must stay on one email_thread so apply creates one
    business object (docs/01, docs/06).

    Cross-mailbox: CC copies use different gmail_thread_ids; bridge onto the
    sender's canonical thread when from+subject match within the window.
    """
    # 1) Coalesce on mailbox-local Gmail threadId first.
    if gmail_thread_id:
        existing_ref = db.execute(
            select(EmailThreadGmailRef).where(
                EmailThreadGmailRef.mailbox == mailbox,
                EmailThreadGmailRef.gmail_thread_id == gmail_thread_id,
            )
        ).scalar_one_or_none()
        if existing_ref is not None:
            thread = db.get(EmailThread, existing_ref.thread_id)
            if thread is not None:
                return _touch_thread(thread, subject=subject, received_at=received_at)

    # 1b) Cross-mailbox bridge (CC/Bcc → sender's conversation).
    from app.services.conversation_dedupe import find_cross_mailbox_bridge_thread

    bridged = find_cross_mailbox_bridge_thread(
        db,
        mailbox=mailbox,
        from_email=from_email,
        subject=subject,
        received_at=received_at,
    )
    if bridged is not None:
        thread = _touch_thread(bridged, subject=subject, received_at=received_at)
        return _ensure_gmail_ref(
            db, thread=thread, mailbox=mailbox, gmail_thread_id=gmail_thread_id
        )

    # 2) RFC conversation key (Message-ID / References / In-Reply-To).
    thread = db.execute(
        select(EmailThread).where(EmailThread.rfc_thread_key == rfc_thread_key)
    ).scalar_one_or_none()
    if thread is None:
        try:
            with db.begin_nested():
                thread = EmailThread(
                    rfc_thread_key=rfc_thread_key,
                    subject=subject,
                    last_msg_at=received_at,
                )
                db.add(thread)
                db.flush()
        except IntegrityError:
            thread = db.execute(
                select(EmailThread).where(EmailThread.rfc_thread_key == rfc_thread_key)
            ).scalar_one()

    thread = _touch_thread(thread, subject=subject, received_at=received_at)
    return _ensure_gmail_ref(
        db, thread=thread, mailbox=mailbox, gmail_thread_id=gmail_thread_id
    )


def _lookup_raw(
    db: Session,
    *,
    rfc_message_id: str | None,
    fb_hash: str | None,
) -> RawEmail | None:
    if rfc_message_id:
        return db.execute(
            select(RawEmail).where(RawEmail.rfc_message_id == rfc_message_id)
        ).scalar_one_or_none()
    if fb_hash:
        return db.execute(
            select(RawEmail).where(RawEmail.fallback_hash == fb_hash)
        ).scalar_one_or_none()
    return None


def _add_mailbox_sighting(
    db: Session,
    *,
    raw: RawEmail,
    mailbox: str,
    gmail_message_id: str,
    gmail_thread_id: str | None,
    history_id: str | None,
) -> None:
    """Attach a per-mailbox sighting; no-op if already present (race-safe)."""
    existing = db.execute(
        select(RawEmailMailbox).where(
            RawEmailMailbox.mailbox == mailbox,
            RawEmailMailbox.gmail_message_id == gmail_message_id,
        )
    ).scalar_one_or_none()
    if existing is not None:
        return
    try:
        with db.begin_nested():
            db.add(
                RawEmailMailbox(
                    raw_email_id=raw.id,
                    mailbox=mailbox,
                    gmail_message_id=gmail_message_id,
                    gmail_thread_id=gmail_thread_id,
                    history_id=history_id,
                )
            )
            db.flush()
    except IntegrityError:
        pass

    if raw.thread_id and gmail_thread_id:
        existing_ref = db.execute(
            select(EmailThreadGmailRef).where(
                EmailThreadGmailRef.mailbox == mailbox,
                EmailThreadGmailRef.gmail_thread_id == gmail_thread_id,
            )
        ).scalar_one_or_none()
        if existing_ref is None:
            try:
                with db.begin_nested():
                    db.add(
                        EmailThreadGmailRef(
                            thread_id=raw.thread_id,
                            mailbox=mailbox,
                            gmail_thread_id=gmail_thread_id,
                        )
                    )
                    db.flush()
            except IntegrityError:
                pass


def _safe_storage_filename(filename: str) -> str:
    """Sanitize attachment name for MinIO/S3 object keys (no unsupported chars)."""
    name = (filename or "attachment").strip() or "attachment"
    # Drop path segments and control/non-ASCII that MinIO rejects
    name = name.replace("\\", "/").split("/")[-1]
    cleaned = []
    for ch in name:
        o = ord(ch)
        if ch in ("/", "\\", "\0") or o < 32 or o == 127:
            cleaned.append("_")
        elif o > 126:
            # Non-ASCII often breaks MinIO object names depending on config
            cleaned.append("_")
        else:
            cleaned.append(ch)
    out = "".join(cleaned).strip(" .") or "attachment"
    return out[:180]


def _store_attachments(
    db: Session,
    *,
    raw_email_id: uuid.UUID,
    mailbox: str,
    gmail_message_id: str,
    payload: dict[str, Any] | None,
    adapter: Any | None,
) -> list[dict[str, Any]]:
    """Upload attachments to MinIO; create document rows; return metadata list."""
    meta: list[dict[str, Any]] = []
    for part in _attachment_parts(payload):
        filename = part.get("filename") or "attachment"
        mime = part.get("mimeType") or "application/octet-stream"
        body = part.get("body") or {}
        att_id = body.get("attachmentId")
        data = b""
        if att_id and adapter is not None:
            data = adapter.get_attachment(mailbox, gmail_message_id, att_id)
        elif body.get("data"):
            data = _decode_b64(body.get("data"))
        content_hash = hashlib.sha256(data).hexdigest() if data else None
        safe_name = _safe_storage_filename(filename)
        key = f"raw_email/{raw_email_id}/{content_hash or uuid.uuid4()}/{safe_name}"
        storage_ref = storage.put_bytes(key, data, content_type=mime) if data else key
        doc = Document(
            object_id=None,
            filename=filename,
            content_hash=content_hash,
            mime_type=mime,
            storage_ref=storage_ref,
        )
        db.add(doc)
        db.flush()
        meta.append(
            {
                "filename": filename,
                "mime": mime,
                "storage_ref": storage_ref,
                "hash": content_hash,
                "document_id": str(doc.id),
            }
        )
    return meta


def ingest_message(
    db: Session,
    mailbox: str,
    gmail_msg: dict[str, Any],
    *,
    adapter: Any | None = None,
) -> dict[str, Any]:
    """
    Persist a Gmail message as canonical raw_email + mailbox sighting.

    Returns one of:
      {"skipped": True, "reason": "already_seen"}
      {"sighting": True, "raw_email_id": "..."}
      {"is_new": True, "raw_email_id": "...", "ignored": bool}
    """
    gmail_message_id = gmail_msg.get("id")
    if not gmail_message_id:
        return {"skipped": True, "reason": "missing_gmail_id"}

    existing_sighting = db.execute(
        select(RawEmailMailbox).where(
            RawEmailMailbox.mailbox == mailbox,
            RawEmailMailbox.gmail_message_id == gmail_message_id,
        )
    ).scalar_one_or_none()
    if existing_sighting is not None:
        return {
            "skipped": True,
            "reason": "already_seen",
            "raw_email_id": str(existing_sighting.raw_email_id),
        }

    payload = gmail_msg.get("payload") or {}
    headers = header_map(payload.get("headers"))
    rfc_message_id = resolve_rfc_message_id(headers)
    from_email = extract_address(headers.get("from"))
    to_emails = extract_address_list(headers.get("to"))
    cc_emails = extract_address_list(headers.get("cc"))
    subject = headers.get("subject")
    body_text, body_html = _extract_bodies(payload)
    received_at = _parse_received_at(headers, gmail_msg)
    gmail_thread_id = gmail_msg.get("threadId")
    history_id = str(gmail_msg["historyId"]) if gmail_msg.get("historyId") is not None else None

    fb_hash: str | None = None
    if not rfc_message_id:
        fb_hash = fallback_hash(
            from_email,
            headers.get("date"),
            subject,
            (body_text or body_html or "")[:500],
        )

    # Lookup existing canonical
    raw = _lookup_raw(db, rfc_message_id=rfc_message_id, fb_hash=fb_hash)

    if raw is not None:
        _add_mailbox_sighting(
            db,
            raw=raw,
            mailbox=mailbox,
            gmail_message_id=gmail_message_id,
            gmail_thread_id=gmail_thread_id,
            history_id=history_id,
        )
        return {"sighting": True, "raw_email_id": str(raw.id)}

    # New canonical message
    thread_key = derive_rfc_thread_key(
        rfc_message_id,
        in_reply_to=headers.get("in-reply-to"),
        references=headers.get("references"),
    )
    if not rfc_message_id and fb_hash:
        # ensure thread key still unique-ish when no Message-ID
        thread_key = derive_rfc_thread_key(
            fb_hash,
            in_reply_to=headers.get("in-reply-to"),
            references=headers.get("references"),
        )

    thread = _upsert_thread(
        db,
        rfc_thread_key=thread_key,
        subject=subject,
        received_at=received_at,
        mailbox=mailbox,
        gmail_thread_id=gmail_thread_id,
        from_email=from_email,
    )

    decision = should_ignore_email(
        from_email=from_email,
        label_ids=list(gmail_msg.get("labelIds") or []),
    )
    processing_state = "ignored" if decision.ignore else "pending"

    # Race-safe insert: another worker/mailbox may have created the same Message-ID.
    try:
        with db.begin_nested():
            raw = RawEmail(
                rfc_message_id=rfc_message_id,
                fallback_hash=fb_hash,
                thread_id=thread.id,
                from_email=from_email,
                to_emails=to_emails,
                cc_emails=cc_emails,
                subject=subject,
                body_text=body_text,
                body_html=body_html,
                received_at=received_at,
                raw_headers=headers,
                attachments=[],
                processing_state=processing_state,
                first_mailbox=mailbox,
            )
            db.add(raw)
            db.flush()
    except IntegrityError:
        raw = _lookup_raw(db, rfc_message_id=rfc_message_id, fb_hash=fb_hash)
        if raw is None:
            raise
        _add_mailbox_sighting(
            db,
            raw=raw,
            mailbox=mailbox,
            gmail_message_id=gmail_message_id,
            gmail_thread_id=gmail_thread_id,
            history_id=history_id,
        )
        return {"sighting": True, "raw_email_id": str(raw.id)}

    attachments_meta = _store_attachments(
        db,
        raw_email_id=raw.id,
        mailbox=mailbox,
        gmail_message_id=gmail_message_id,
        payload=payload,
        adapter=adapter,
    )
    raw.attachments = attachments_meta

    _add_mailbox_sighting(
        db,
        raw=raw,
        mailbox=mailbox,
        gmail_message_id=gmail_message_id,
        gmail_thread_id=gmail_thread_id,
        history_id=history_id,
    )

    # A reply on a thread that already has a business object belongs to that
    # chain. Leave it linked instead of a new unclassified item (and a second
    # object if someone classifies it later).
    linked_existing = False
    if not decision.ignore:
        from app.services.apply_extraction import _find_thread_object

        existing_obj = _find_thread_object(db, raw)
        if existing_obj is not None:
            raw.object_id = existing_obj.id
            raw.processing_state = "linked"
            linked_existing = True

    result: dict[str, Any] = {
        "is_new": True,
        "raw_email_id": str(raw.id),
        "ignored": decision.ignore,
        "linked_existing": linked_existing,
    }
    if decision.reason:
        result["ignore_reason"] = decision.reason
    return result
