"""Slice 2–4 core loop: ingest → classify(mock) → apply → triage accept."""

from __future__ import annotations

import base64
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.service import MockAIService
from app.core.security import CurrentUser, UserRole
from app.models.activity import Activity, ClassificationFeedback, RawEmail
from app.models.enums import TriageState
from app.models.identity import AppUser
from app.services.apply_extraction import apply_classification_and_extraction
from app.services.ingest import ingest_message


def _msg(message_id: str, gmail_id: str) -> dict:
    body = "Please send RFQ quotation for cleaning system by Friday."
    raw = base64.urlsafe_b64encode(body.encode()).decode().rstrip("=")
    return {
        "id": gmail_id,
        "threadId": f"t-{gmail_id}",
        "labelIds": ["INBOX"],
        "payload": {
            "mimeType": "text/plain",
            "headers": [
                {"name": "Message-ID", "value": f"<{message_id}>"},
                {"name": "From", "value": "buyer@acme-loop.example"},
                {"name": "To", "value": "sales@vpstechnics.in"},
                {"name": "Subject", "value": "RFQ cleaning system"},
                {"name": "Date", "value": "Fri, 10 Oct 2026 12:00:00 +0000"},
            ],
            "body": {"data": raw, "size": len(body)},
        },
    }


def test_ingest_classify_triage_accept(db_session: Session):
    from app.api import triage as triage_api
    from app.schemas.api import TriageDecisionIn

    mid = f"loop-{uuid4().hex}@mail.example"
    ingested = ingest_message(
        db_session, "sales@vpstechnics.in", _msg(mid, f"g-{uuid4().hex}")
    )
    assert ingested.get("is_new") is True
    raw_id = ingested["raw_email_id"]

    applied = apply_classification_and_extraction(
        db_session, raw_id, MockAIService()
    )
    assert applied["status"] == "ok"
    assert applied.get("object_id")
    object_id = applied["object_id"]

    user = AppUser(
        email=f"loop-{uuid4().hex[:8]}@vpstechnics.in",
        full_name="Loop Manager",
        role="manager",
    )
    db_session.add(user)
    db_session.flush()
    cu = CurrentUser(
        id=user.id, email=user.email, full_name=user.full_name, role=UserRole.manager
    )

    result = triage_api.decide(
        raw_email_id=raw_id,
        body=TriageDecisionIn(action="accept"),
        db=db_session,
        user=cu,
    )
    assert result["ok"] is True
    assert result["object_id"] == object_id

    raw = db_session.get(RawEmail, raw_id)
    assert raw is not None
    assert raw.triage_state == TriageState.accepted

    fb = db_session.execute(
        select(ClassificationFeedback).where(ClassificationFeedback.raw_email_id == raw.id)
    ).scalars().all()
    assert len(fb) >= 1
    acts = db_session.execute(
        select(Activity).where(Activity.object_id == raw.object_id)
    ).scalars().all()
    assert any("Triage" in (a.description or "") for a in acts)
