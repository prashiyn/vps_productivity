"""Slice 2/3 DoD: cross-mailbox CC sighting + no re-classify on duplicate."""

from __future__ import annotations

from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai.service import MockAIService
from app.models.activity import RawEmail, RawEmailMailbox
from app.models.business_object import BusinessObject
from app.services.apply_extraction import apply_classification_and_extraction
from app.services.ingest import ingest_message


def _gmail_msg(
    *,
    gmail_id: str,
    message_id: str,
    subject: str = "RFQ for cleaning system",
    from_email: str = "buyer@acme-test.example",
    to: str = "sales@vpstechnics.in",
    cc: str = "ops@vpstechnics.in",
    body: str = "Please quote for an automated parts cleaning system.",
) -> dict:
    return {
        "id": gmail_id,
        "threadId": f"thread-{gmail_id}",
        "labelIds": ["INBOX"],
        "payload": {
            "headers": [
                {"name": "Message-ID", "value": f"<{message_id}>"},
                {"name": "From", "value": from_email},
                {"name": "To", "value": to},
                {"name": "Cc", "value": cc},
                {"name": "Subject", "value": subject},
                {"name": "Date", "value": "Fri, 10 Oct 2026 10:00:00 +0000"},
            ],
            "mimeType": "text/plain",
            "body": {"data": None},
        },
        # adapter-free path: body extracted empty unless we set snippet-style — use parts
        "snippet": body,
    }


def _gmail_msg_with_body(**kwargs) -> dict:
    """Build a message whose plain body is available without a Gmail adapter."""
    import base64

    msg = _gmail_msg(**kwargs)
    text = kwargs.get("body") or "Please quote for an automated parts cleaning system."
    raw = base64.urlsafe_b64encode(text.encode("utf-8")).decode("ascii").rstrip("=")
    msg["payload"] = {
        **msg["payload"],
        "mimeType": "text/plain",
        "body": {"data": raw, "size": len(text)},
    }
    return msg


def test_cross_mailbox_same_message_id_one_raw_two_sightings(db_session: Session):
    mid = f"shared-{uuid4().hex}@mail.example"
    gid = f"gmail-{uuid4().hex}"
    msg_a = _gmail_msg_with_body(gmail_id=gid, message_id=mid)
    # Same Gmail id is per-mailbox; second mailbox often has a different gmail message id
    # but the same RFC Message-ID (CC'd copy).
    msg_b = _gmail_msg_with_body(gmail_id=f"gmail-{uuid4().hex}", message_id=mid)

    r1 = ingest_message(db_session, "sales@vpstechnics.in", msg_a)
    assert r1.get("is_new") is True
    raw_id = r1["raw_email_id"]

    r2 = ingest_message(db_session, "ops@vpstechnics.in", msg_b)
    assert r2.get("sighting") is True
    assert r2["raw_email_id"] == raw_id

    from uuid import UUID

    rid = UUID(raw_id)
    n_sight = db_session.execute(
        select(func.count())
        .select_from(RawEmailMailbox)
        .where(RawEmailMailbox.raw_email_id == rid)
    ).scalar()
    assert n_sight == 2

    mailboxes = set(
        db_session.execute(
            select(RawEmailMailbox.mailbox).where(RawEmailMailbox.raw_email_id == rid)
        ).scalars()
    )
    assert mailboxes == {"sales@vpstechnics.in", "ops@vpstechnics.in"}
    # Still a single canonical raw_email for this Message-ID
    raws = db_session.execute(
        select(RawEmail).where(RawEmail.rfc_message_id == mid.lower())
    ).scalars().all()
    assert len(raws) == 1


def test_sighting_does_not_reclassify(db_session: Session):
    mid = f"once-{uuid4().hex}@mail.example"
    msg = _gmail_msg_with_body(gmail_id=f"g-{uuid4().hex}", message_id=mid)
    first = ingest_message(db_session, "sales@vpstechnics.in", msg)
    raw_id = first["raw_email_id"]

    # Second mailbox sighting before classify (avoid begin_nested after apply's commit).
    msg2 = _gmail_msg_with_body(gmail_id=f"g-{uuid4().hex}", message_id=mid)
    sight = ingest_message(db_session, "ops@vpstechnics.in", msg2)
    assert sight.get("sighting") is True
    assert sight["raw_email_id"] == raw_id

    ai = MockAIService()
    out1 = apply_classification_and_extraction(db_session, raw_id, ai)
    assert out1.get("status") == "ok"
    obj_id = out1.get("object_id")
    assert obj_id

    out2 = apply_classification_and_extraction(db_session, raw_id, ai)
    assert out2.get("status") == "skipped"
    assert out2.get("reason") in {"already_processed", "already_linked"}
    assert out2.get("object_id") == obj_id
    linked = db_session.execute(
        select(RawEmail.object_id).where(RawEmail.rfc_message_id == mid.lower())
    ).scalars().all()
    assert linked == [__import__("uuid").UUID(obj_id)]


def test_reply_on_existing_thread_links_instead_of_staying_pending(db_session: Session):
    """A later message on a thread that already has an object joins that chain."""
    root_id = f"etch-{uuid4().hex}@mail.example"
    thread = f"gt-etch-{uuid4().hex[:8]}"
    first = _gmail_msg(
        gmail_id=f"g-{uuid4().hex}",
        message_id=root_id,
        subject="Etch auto line",
    )
    first["threadId"] = thread
    ingested = ingest_message(db_session, "aithal@vpstechnics.in", first)
    raw = db_session.get(RawEmail, __import__("uuid").UUID(ingested["raw_email_id"]))
    assert raw is not None
    from app.models.enums import ObjectType
    from app.services.object_engine import create_business_object

    obj = create_business_object(
        db_session, object_type=ObjectType.engineering, title="Etch auto line"
    )
    raw.object_id = obj.id
    raw.processing_state = "linked"
    db_session.flush()

    reply_id = f"etch-re-{uuid4().hex}@mail.example"
    reply = _gmail_msg(
        gmail_id=f"g-{uuid4().hex}",
        message_id=reply_id,
        subject="Re: Etch auto line",
    )
    reply["threadId"] = thread
    reply["payload"]["headers"].append({"name": "In-Reply-To", "value": f"<{root_id}>"})
    result = ingest_message(db_session, "aithal@vpstechnics.in", reply)
    assert result.get("linked_existing") is True
    reply_raw = db_session.get(RawEmail, __import__("uuid").UUID(result["raw_email_id"]))
    assert reply_raw is not None
    assert reply_raw.object_id == obj.id
    assert reply_raw.processing_state == "linked"
