"""Fetch a stored raw_email's current content live from Gmail (display only)."""

from __future__ import annotations

import logging
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.activity import RawEmail, RawEmailMailbox
from app.services.email_identity import (
    extract_address,
    extract_address_list,
    header_map,
    recipients_from_raw,
)
from app.services.ingest import _attachment_parts, _extract_bodies, _parse_received_at
from integrations.gmail.adapter import get_gmail_adapter

logger = logging.getLogger(__name__)


def _sightings(db: Session, raw_email_id: UUID) -> list[RawEmailMailbox]:
    return list(
        db.execute(
            select(RawEmailMailbox)
            .where(RawEmailMailbox.raw_email_id == raw_email_id)
            .order_by(RawEmailMailbox.first_seen_at.asc())
        )
        .scalars()
        .all()
    )


def _stored_attachment_doc_ids(raw: RawEmail) -> dict[str, str]:
    """filename lower → document_id from ingest-time metadata."""
    out: dict[str, str] = {}
    for att in raw.attachments or []:
        if not isinstance(att, dict):
            continue
        name = (att.get("filename") or att.get("name") or "").strip().lower()
        doc_id = att.get("document_id")
        if name and doc_id:
            out[name] = str(doc_id)
    return out


def _serialize_stored(
    raw: RawEmail,
    mailboxes: list[str],
    *,
    live: bool,
    error: str | None = None,
) -> dict[str, Any]:
    atts: list[dict[str, Any]] = []
    for att in raw.attachments or []:
        if isinstance(att, dict):
            atts.append(
                {
                    "filename": att.get("filename") or att.get("name"),
                    "mime": att.get("mime") or att.get("mime_type"),
                    "document_id": att.get("document_id"),
                    "gmail_attachment_id": None,
                }
            )
        elif isinstance(att, str):
            atts.append(
                {
                    "filename": att,
                    "mime": None,
                    "document_id": None,
                    "gmail_attachment_id": None,
                }
            )
    to_emails, cc_emails = recipients_from_raw(raw)
    return {
        "raw_email_id": raw.id,
        "subject": raw.subject,
        "from_email": raw.from_email,
        "to_emails": to_emails,
        "cc_emails": cc_emails,
        "received_at": raw.received_at,
        "body_text": raw.body_text,
        "body_html": raw.body_html,
        "mailboxes": mailboxes,
        "attachments": atts,
        "object_id": raw.object_id,
        "thread_id": raw.thread_id,
        "live": live,
        "error": error,
        "gmail_mailbox": None,
        "gmail_message_id": None,
    }


def fetch_live_email(db: Session, raw_email_id: UUID) -> dict[str, Any]:
    """Pull the message again from Gmail; fall back to DB copy on failure."""
    raw = db.get(RawEmail, raw_email_id)
    if not raw:
        raise LookupError("raw_email not found")

    sightings = _sightings(db, raw_email_id)
    mailboxes = [s.mailbox for s in sightings]
    if not sightings:
        if raw.first_mailbox:
            mailboxes = [raw.first_mailbox]
        return _serialize_stored(
            raw, mailboxes, live=False, error="No Gmail message reference stored"
        )

    adapter = get_gmail_adapter()
    last_error: str | None = None
    gmail_msg: dict[str, Any] | None = None
    used: RawEmailMailbox | None = None
    for sighting in sightings:
        try:
            gmail_msg, fetch_err = adapter.get_message(
                sighting.mailbox, sighting.gmail_message_id
            )
            if fetch_err and last_error is None:
                last_error = (
                    "Gmail message not found (may be deleted)"
                    if fetch_err == "not_found"
                    else f"Gmail fetch {fetch_err}"
                )
        except Exception as exc:
            last_error = str(exc)
            logger.exception(
                "live Gmail fetch failed %s/%s",
                sighting.mailbox,
                sighting.gmail_message_id,
            )
            gmail_msg = None
        if gmail_msg:
            used = sighting
            break
        if gmail_msg is None and last_error is None:
            last_error = "Gmail returned empty (message may be deleted)"

    if not gmail_msg or not used:
        return _serialize_stored(
            raw,
            mailboxes,
            live=False,
            error=last_error or "Gmail fetch failed",
        )

    payload = gmail_msg.get("payload") or {}
    headers = header_map(payload.get("headers") or [])
    body_text, body_html = _extract_bodies(payload)
    received_at = _parse_received_at(headers, gmail_msg) or raw.received_at
    doc_ids = _stored_attachment_doc_ids(raw)

    attachments: list[dict[str, Any]] = []
    for part in _attachment_parts(payload):
        filename = part.get("filename") or "attachment"
        mime = part.get("mimeType") or "application/octet-stream"
        att_id = (part.get("body") or {}).get("attachmentId")
        attachments.append(
            {
                "filename": filename,
                "mime": mime,
                "gmail_attachment_id": att_id,
                "document_id": doc_ids.get(filename.strip().lower()),
            }
        )

    # If Gmail has no MIME attachments but we stored some, keep stored list
    if not attachments and (raw.attachments or []):
        stored = _serialize_stored(raw, mailboxes, live=True)
        attachments = stored["attachments"]

    # Prefer live headers; fall back to Delivered-To / repaired stored when To is empty
    to_emails = extract_address_list(headers.get("to"))
    if not to_emails:
        stored_to, _ = recipients_from_raw(raw)
        to_emails = stored_to
    if not to_emails:
        delivered = extract_address(headers.get("delivered-to"))
        if delivered:
            to_emails = [delivered]
    cc_emails = extract_address_list(headers.get("cc"))
    if not cc_emails:
        _, stored_cc = recipients_from_raw(raw)
        cc_emails = stored_cc

    return {
        "raw_email_id": raw.id,
        "subject": headers.get("subject") or raw.subject,
        "from_email": extract_address(headers.get("from")) or raw.from_email,
        "to_emails": to_emails,
        "cc_emails": cc_emails,
        "received_at": received_at,
        "body_text": body_text or raw.body_text,
        "body_html": body_html or raw.body_html,
        "mailboxes": mailboxes,
        "attachments": attachments,
        "object_id": raw.object_id,
        "thread_id": raw.thread_id,
        "live": True,
        "error": None,
        "gmail_mailbox": used.mailbox,
        "gmail_message_id": used.gmail_message_id,
    }


def download_live_attachment(
    db: Session, raw_email_id: UUID, attachment_id: str
) -> tuple[bytes, str, str | None]:
    """Return (bytes, filename, mime) for a Gmail attachment on this raw email."""
    raw = db.get(RawEmail, raw_email_id)
    if not raw:
        raise LookupError("raw_email not found")
    sightings = _sightings(db, raw_email_id)
    if not sightings:
        raise LookupError("No Gmail message reference stored")

    adapter = get_gmail_adapter()
    filename = "attachment"
    mime: str | None = None

    # Resolve filename/mime from a fresh message when possible
    for sighting in sightings:
        msg, _err = adapter.get_message(sighting.mailbox, sighting.gmail_message_id)
        if not msg:
            continue
        for part in _attachment_parts(msg.get("payload") or {}):
            body = part.get("body") or {}
            if body.get("attachmentId") == attachment_id:
                filename = part.get("filename") or filename
                mime = part.get("mimeType")
                data = adapter.get_attachment(
                    sighting.mailbox, sighting.gmail_message_id, attachment_id
                )
                if data:
                    return data, filename, mime or "application/octet-stream"
        # Try download even if part metadata missing (id still valid)
        data = adapter.get_attachment(
            sighting.mailbox, sighting.gmail_message_id, attachment_id
        )
        if data:
            return data, filename, mime or "application/octet-stream"

    raise LookupError("Attachment not found in Gmail")
