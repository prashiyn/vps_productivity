"""Link email attachments (document rows) onto their business object."""

from __future__ import annotations

import logging
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.activity import Document, RawEmail

logger = logging.getLogger(__name__)


def document_ids_from_attachments(attachments: list | None) -> list[uuid.UUID]:
    ids: list[uuid.UUID] = []
    for att in attachments or []:
        if not isinstance(att, dict):
            continue
        raw_id = att.get("document_id")
        if not raw_id:
            continue
        try:
            ids.append(uuid.UUID(str(raw_id)))
        except ValueError:
            continue
    return ids


def link_documents_for_raw_email(db: Session, raw: RawEmail) -> int:
    """Set document.object_id from raw_email.attachments once the email is linked.

    Documents are created at ingest (before classification) with object_id=NULL.
    Call this whenever raw.object_id is assigned.
    """
    if raw.object_id is None:
        return 0
    linked = 0
    for doc_id in document_ids_from_attachments(raw.attachments):
        doc = db.get(Document, doc_id)
        if doc is None:
            continue
        if doc.object_id is None:
            doc.object_id = raw.object_id
            linked += 1
        elif doc.object_id != raw.object_id:
            # Prefer the email's current object (thread consolidation may move emails).
            doc.object_id = raw.object_id
            linked += 1
    return linked


def backfill_all_document_object_links(db: Session) -> dict[str, int]:
    """One-shot: attach every document referenced by a linked raw_email."""
    rows = db.execute(
        select(RawEmail).where(
            RawEmail.object_id.is_not(None),
            RawEmail.attachments.is_not(None),
        )
    ).scalars().all()
    emails = 0
    docs = 0
    for raw in rows:
        n = link_documents_for_raw_email(db, raw)
        if n:
            emails += 1
            docs += n
    db.commit()
    return {"emails_touched": emails, "documents_linked": docs}


def documents_for_object(db: Session, object_id: uuid.UUID) -> list[Document]:
    """Documents for an object: direct FK plus any still only referenced via linked emails."""
    by_id: dict[uuid.UUID, Document] = {}
    for doc in db.execute(select(Document).where(Document.object_id == object_id)).scalars():
        by_id[doc.id] = doc

    emails = db.execute(select(RawEmail).where(RawEmail.object_id == object_id)).scalars().all()
    missing_ids: list[uuid.UUID] = []
    for raw in emails:
        for doc_id in document_ids_from_attachments(raw.attachments):
            if doc_id not in by_id:
                missing_ids.append(doc_id)
    if missing_ids:
        for doc in db.execute(select(Document).where(Document.id.in_(missing_ids))).scalars():
            by_id[doc.id] = doc
            if doc.object_id is None:
                doc.object_id = object_id

    return sorted(by_id.values(), key=lambda d: (d.filename or "", str(d.id)))


def serialize_document(d: Document) -> dict[str, Any]:
    return {
        "id": d.id,
        "filename": d.filename,
        "mime_type": d.mime_type,
        "extracted_text": (d.extracted_text or "")[:2000],
        "storage_ref": d.storage_ref,
    }
