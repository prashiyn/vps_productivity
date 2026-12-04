"""Slice 8 — enrichment propose → confirm (original_text retained, audited)."""

from __future__ import annotations

import asyncio
import io
import uuid

import pytest
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.datastructures import Headers
from starlette.datastructures import UploadFile as StarletteUploadFile

from app.ai.service import MockAIService
from app.models.activity import Activity, AuditLog, Commitment, Document
from app.models.assignee import Assignee
from app.models.details import RfqDetails, TaskDetails
from app.models.enums import ActivityType, ObjectType, SourceType, UniversalStatus
from app.models.identity import AppUser
from app.schemas.ai_contracts import ObjectContext
from app.services.object_engine import create_business_object

_TEST_EMAIL_DOMAIN = "wct-test.invalid"


def _user_and_assignee(db: Session) -> tuple[AppUser, Assignee]:
    email = f"u-{uuid.uuid4()}@{_TEST_EMAIL_DOMAIN}"
    user = AppUser(email=email, full_name="U", role="member")
    db.add(user)
    db.flush()
    assignee = Assignee(name="U", email=email, source="manual", is_active=True)
    db.add(assignee)
    db.flush()
    return user, assignee


def _cu(user: AppUser):
    from app.core.security import CurrentUser, UserRole

    return CurrentUser(
        id=user.id, email=user.email, full_name=user.full_name, role=UserRole.member
    )


def test_mock_parse_enrichment_extracts_fields():
    ai = MockAIService()
    result = ai.parse_enrichment(
        ObjectContext(object_code="RFQ-2026-00001", object_type="rfq", title="Pump"),
        "Called customer. next_action: Send revised quote. due: 2026-10-12. "
        "We will send drawings by 2026-10-15. Please follow up.",
    )
    assert result.activity_type == "phone_call"
    fields = {fu.field: fu.value for fu in result.field_updates}
    assert fields["next_action"] == "Send revised quote"
    assert fields["due_at"] == "2026-10-12"
    assert any(t.title == "Follow up on conversation" for t in result.suggested_tasks)
    assert any(c.party == "vps" for c in result.commitments)


def test_mock_parse_enrichment_dated_follow_up():
    ai = MockAIService()
    result = ai.parse_enrichment(
        ObjectContext(object_code="RFQ-2026-00002", object_type="rfq", title="Pump"),
        "have to follow up on 8 Nov 2026",
    )
    fields = {fu.field: fu.value for fu in result.field_updates}
    assert fields.get("follow_up_at") == "2026-11-08"
    assert "follow_up_note" in fields
    task = next(t for t in result.suggested_tasks if "Follow up" in t.title)
    assert str(task.due).startswith("2026-11-08")


def test_mock_parse_enrichment_matches_docs_06_example_shape():
    """docs/06 §7.3 example: technical_requirements + quotation_deadline + tasks."""
    ai = MockAIService()
    result = ai.parse_enrichment(
        ObjectContext(object_code="RFQ-0267", object_type="rfq", title="ABC"),
        "Spoke to Mr Rao — 16 hrs/day, max part 450×300×200 mm, "
        "quote by 2026-09-18. They want automatic loading. Update quotation scope.",
    )
    fields = {fu.field: fu.value for fu in result.field_updates}
    assert "quotation_deadline" in fields
    assert fields["quotation_deadline"] == "2026-09-18"
    assert "technical_requirements" in fields
    assert "16 hrs/day" in fields["technical_requirements"] or "automatic loading" in fields[
        "technical_requirements"
    ]
    titles = {t.title for t in result.suggested_tasks}
    assert "Prepare automatic-loading concept" in titles
    assert "Update quotation scope" in titles
    assert any(c.text == "Send quotation" for c in result.commitments)


def test_enrich_propose_keeps_original_text_without_mutating(db_session: Session, monkeypatch):
    from app.api import enrichment as enrichment_api
    from app.ai import service as ai_mod
    from app.schemas.api import EnrichmentIn

    user, assignee = _user_and_assignee(db_session)
    obj = create_business_object(
        db_session,
        object_type=ObjectType.rfq,
        title="Enrich me",
        next_action="Old action",
        owner_id=assignee.id,
        created_by=user.id,
    )
    db_session.flush()
    original_next = obj.next_action
    monkeypatch.setattr(ai_mod, "get_ai_service", lambda: MockAIService())

    body = EnrichmentIn(
        text="Phone call with plant. next_action: Prepare BOM. due: 2026-10-20",
        kind="phone_call",
    )
    proposal = enrichment_api.enrich(obj.id, body, db=db_session, user=_cu(user))

    assert proposal.activity_id is not None
    assert proposal.confirmed is False
    activity = db_session.get(Activity, proposal.activity_id)
    assert activity is not None
    assert activity.original_text == body.text
    assert activity.activity_type == ActivityType.phone_call
    db_session.refresh(obj)
    assert obj.next_action == original_next
    assert any(fu.get("field") == "next_action" for fu in proposal.field_updates)


def test_enrich_propose_surfaces_rate_limit_instead_of_empty_tasks(
    db_session: Session, monkeypatch
):
    """Quota exhaustion must not look like 'AI found nothing to propose'."""
    from app.api import enrichment as enrichment_api
    from app.schemas.api import EnrichmentIn

    user, assignee = _user_and_assignee(db_session)
    obj = create_business_object(
        db_session,
        object_type=ObjectType.rfq,
        title="Rate limited",
        owner_id=assignee.id,
        created_by=user.id,
    )
    db_session.flush()

    def _boom(*_a, **_k):
        raise Exception("litellm.RateLimitError: geminiException - RESOURCE_EXHAUSTED 429")

    monkeypatch.setattr(enrichment_api, "_run_parse_enrichment", _boom)

    with pytest.raises(HTTPException) as exc:
        enrichment_api.enrich(
            obj.id,
            EnrichmentIn(text="1. Ranjit to send evidence tomorrow", kind="verbal_conversation"),
            db=db_session,
            user=_cu(user),
        )
    assert exc.value.status_code == 503
    assert "rate-limited" in str(exc.value.detail).lower()
    n = db_session.execute(
        select(Activity).where(
            Activity.object_id == obj.id, Activity.original_text.is_not(None)
        )
    ).scalars().all()
    assert n == []


def test_enrich_confirm_schedules_dated_follow_up(db_session: Session, monkeypatch):
    from app.api import enrichment as enrichment_api
    from app.ai import service as ai_mod
    from app.schemas.api import EnrichmentConfirmIn, EnrichmentIn

    user, assignee = _user_and_assignee(db_session)
    obj = create_business_object(
        db_session,
        object_type=ObjectType.rfq,
        title="Follow up enrich",
        owner_id=assignee.id,
        created_by=user.id,
    )
    db_session.flush()
    monkeypatch.setattr(ai_mod, "get_ai_service", lambda: MockAIService())
    cu = _cu(user)

    proposal = enrichment_api.enrich(
        obj.id,
        EnrichmentIn(text="have to follow up on 8 Nov 2026", kind="note"),
        db=db_session,
        user=cu,
    )
    result = enrichment_api.confirm_enrichment(
        obj.id,
        EnrichmentConfirmIn(
            activity_id=proposal.activity_id,
            apply_field_updates=True,
            apply_tasks=True,
            apply_commitments=False,
        ),
        db=db_session,
        user=cu,
    )
    assert result["ok"] is True
    assert result["applied"].get("follow_up")
    db_session.refresh(obj)
    assert obj.follow_up_at is not None
    assert obj.follow_up_at.date().isoformat() == "2026-11-08"
    assert obj.follow_up_owner_id == user.id


def test_enrich_confirm_applies_audited_updates_tasks_summary(db_session: Session, monkeypatch):
    from app.api import enrichment as enrichment_api
    from app.ai import service as ai_mod
    from app.schemas.api import EnrichmentConfirmIn, EnrichmentIn

    user, assignee = _user_and_assignee(db_session)
    obj = create_business_object(
        db_session,
        object_type=ObjectType.rfq,
        title="Confirm enrich",
        owner_id=assignee.id,
        created_by=user.id,
        ai_summary="Prior summary",
    )
    db_session.flush()
    monkeypatch.setattr(ai_mod, "get_ai_service", lambda: MockAIService())
    cu = _cu(user)

    proposal = enrichment_api.enrich(
        obj.id,
        EnrichmentIn(
            text=(
                "next_action: Call buyer. due: 2026-11-01. "
                "We will send quote by 2026-11-05. follow up. "
                "requirement: automatic loading. quote by 2026-11-01."
            ),
            kind="verbal_conversation",
        ),
        db=db_session,
        user=cu,
    )
    result = enrichment_api.confirm_enrichment(
        obj.id,
        EnrichmentConfirmIn(
            activity_id=proposal.activity_id,
            apply_field_updates=True,
            apply_tasks=True,
            apply_commitments=True,
        ),
        db=db_session,
        user=cu,
    )
    assert result["ok"] is True
    assert result["applied"]["confirmed"] is True
    assert result["applied"]["summary_refreshed"] is True
    db_session.refresh(obj)
    assert obj.next_action == "Call buyer"
    assert obj.due_at is not None
    assert obj.ai_summary and obj.ai_summary != "Prior summary"

    details = db_session.get(RfqDetails, obj.id)
    assert details is not None
    assert details.technical_requirements and "automatic loading" in details.technical_requirements
    assert details.quotation_deadline is not None

    audits = list(
        db_session.execute(
            select(AuditLog).where(
                AuditLog.entity_id == obj.id,
                AuditLog.reason == "enrichment_confirm",
            )
        ).scalars()
    )
    assert any(a.field == "next_action" for a in audits)

    commitments = list(
        db_session.execute(select(Commitment).where(Commitment.object_id == obj.id)).scalars()
    )
    assert len(commitments) >= 1

    task_details = list(
        db_session.execute(
            select(TaskDetails).where(TaskDetails.parent_object_id == obj.id)
        ).scalars()
    )
    assert len(task_details) >= 1


def test_enrich_confirm_is_idempotent(db_session: Session, monkeypatch):
    from app.api import enrichment as enrichment_api
    from app.ai import service as ai_mod
    from app.schemas.api import EnrichmentConfirmIn, EnrichmentIn

    user, _a = _user_and_assignee(db_session)
    obj = create_business_object(
        db_session, object_type=ObjectType.rfq, title="Idempotent", created_by=user.id
    )
    db_session.flush()
    monkeypatch.setattr(ai_mod, "get_ai_service", lambda: MockAIService())
    cu = _cu(user)
    proposal = enrichment_api.enrich(
        obj.id,
        EnrichmentIn(text="next_action: Once only.", kind="note"),
        db=db_session,
        user=cu,
    )
    enrichment_api.confirm_enrichment(
        obj.id,
        EnrichmentConfirmIn(activity_id=proposal.activity_id),
        db=db_session,
        user=cu,
    )
    with pytest.raises(HTTPException) as ei:
        enrichment_api.confirm_enrichment(
            obj.id,
            EnrichmentConfirmIn(activity_id=proposal.activity_id),
            db=db_session,
            user=cu,
        )
    assert ei.value.status_code == 409


def test_enrich_confirm_selected_fields_and_skip(db_session: Session, monkeypatch):
    from app.api import enrichment as enrichment_api
    from app.ai import service as ai_mod
    from app.schemas.api import EnrichmentConfirmIn, EnrichmentIn

    user, _a = _user_and_assignee(db_session)
    obj = create_business_object(
        db_session,
        object_type=ObjectType.rfq,
        title="Selective",
        next_action="Keep me",
        created_by=user.id,
    )
    db_session.flush()
    monkeypatch.setattr(ai_mod, "get_ai_service", lambda: MockAIService())
    cu = _cu(user)
    proposal = enrichment_api.enrich(
        obj.id,
        EnrichmentIn(
            text="next_action: Change me. due: 2026-12-01. priority: high. follow up",
            kind="note",
        ),
        db=db_session,
        user=cu,
    )
    enrichment_api.confirm_enrichment(
        obj.id,
        EnrichmentConfirmIn(
            activity_id=proposal.activity_id,
            apply_field_updates=True,
            apply_tasks=False,
            apply_commitments=False,
            selected_fields=["priority"],
        ),
        db=db_session,
        user=cu,
    )
    db_session.refresh(obj)
    assert obj.next_action == "Keep me"
    assert obj.priority.value == "high"
    assert obj.due_at is None


def test_enrich_confirm_task_assignees(db_session: Session, monkeypatch):
    from app.api import enrichment as enrichment_api
    from app.ai import service as ai_mod
    from app.models.business_object import BusinessObject
    from app.schemas.api import EnrichmentConfirmIn, EnrichmentIn

    user, default_assignee = _user_and_assignee(db_session)
    other = Assignee(
        name="Suresh",
        email=f"suresh-{uuid.uuid4()}@{_TEST_EMAIL_DOMAIN}",
        source="manual",
        is_active=True,
    )
    db_session.add(other)
    db_session.flush()
    obj = create_business_object(
        db_session, object_type=ObjectType.rfq, title="Assignees", created_by=user.id
    )
    db_session.flush()
    monkeypatch.setattr(ai_mod, "get_ai_service", lambda: MockAIService())
    cu = _cu(user)
    proposal = enrichment_api.enrich(
        obj.id,
        EnrichmentIn(text="Please follow up on conversation.", kind="verbal_conversation"),
        db=db_session,
        user=cu,
    )
    enrichment_api.confirm_enrichment(
        obj.id,
        EnrichmentConfirmIn(
            activity_id=proposal.activity_id,
            apply_field_updates=False,
            apply_tasks=True,
            apply_commitments=False,
            task_assignees={"Follow up on conversation": other.id},
        ),
        db=db_session,
        user=cu,
    )
    child_ids = [
        td.object_id
        for td in db_session.execute(
            select(TaskDetails).where(TaskDetails.parent_object_id == obj.id)
        ).scalars()
    ]
    assert child_ids
    child = db_session.get(BusinessObject, child_ids[0])
    assert child is not None
    assert child.owner_id == other.id
    assert child.owner_id != default_assignee.id


def test_enrich_confirm_can_skip_updates(db_session: Session, monkeypatch):
    from app.api import enrichment as enrichment_api
    from app.ai import service as ai_mod
    from app.schemas.api import EnrichmentConfirmIn, EnrichmentIn

    user, _assignee = _user_and_assignee(db_session)
    obj = create_business_object(
        db_session,
        object_type=ObjectType.rfq,
        title="Skip enrich",
        next_action="Keep me",
        created_by=user.id,
    )
    db_session.flush()
    monkeypatch.setattr(ai_mod, "get_ai_service", lambda: MockAIService())
    cu = _cu(user)
    proposal = enrichment_api.enrich(
        obj.id,
        EnrichmentIn(text="next_action: Change me. follow up", kind="note"),
        db=db_session,
        user=cu,
    )
    enrichment_api.confirm_enrichment(
        obj.id,
        EnrichmentConfirmIn(
            activity_id=proposal.activity_id,
            apply_field_updates=False,
            apply_tasks=False,
            apply_commitments=False,
        ),
        db=db_session,
        user=cu,
    )
    db_session.refresh(obj)
    assert obj.next_action == "Keep me"


def test_get_object_includes_tasks_and_commitments(db_session: Session, monkeypatch):
    from app.api import enrichment as enrichment_api
    from app.api import objects as objects_api
    from app.ai import service as ai_mod
    from app.schemas.api import EnrichmentConfirmIn, EnrichmentIn

    user, assignee = _user_and_assignee(db_session)
    obj = create_business_object(
        db_session,
        object_type=ObjectType.rfq,
        title="Thread payload",
        owner_id=assignee.id,
        created_by=user.id,
    )
    db_session.flush()
    monkeypatch.setattr(ai_mod, "get_ai_service", lambda: MockAIService())
    cu = _cu(user)
    proposal = enrichment_api.enrich(
        obj.id,
        EnrichmentIn(
            text=(
                "next_action: Send quote. follow up. "
                "We will send quote by 2026-11-20."
            ),
            kind="verbal_conversation",
        ),
        db=db_session,
        user=cu,
    )
    enrichment_api.confirm_enrichment(
        obj.id,
        EnrichmentConfirmIn(activity_id=proposal.activity_id),
        db=db_session,
        user=cu,
    )
    payload = objects_api.get_object(obj.id, db=db_session, user=cu)
    assert len(payload["tasks"]) >= 1
    assert len(payload["commitments"]) >= 1
    assert payload["tasks"][0]["title"]


def test_upload_document_creates_activity(db_session: Session):
    from app.api import enrichment as enrichment_api

    user, assignee = _user_and_assignee(db_session)
    obj = create_business_object(
        db_session,
        object_type=ObjectType.rfq,
        title="Docs",
        owner_id=assignee.id,
        created_by=user.id,
    )
    db_session.flush()
    cu = _cu(user)

    content = b"%PDF-1.4 mock"
    upload = StarletteUploadFile(
        filename="spec.pdf",
        file=io.BytesIO(content),
        headers=Headers({"content-type": "application/pdf"}),
    )
    out = asyncio.run(enrichment_api.upload_document(obj.id, upload, db=db_session, user=cu))
    assert out["filename"] == "spec.pdf"
    docs = list(db_session.execute(select(Document).where(Document.object_id == obj.id)).scalars())
    assert len(docs) == 1
    acts = list(
        db_session.execute(
            select(Activity).where(
                Activity.object_id == obj.id,
                Activity.activity_type == ActivityType.document_uploaded,
            )
        ).scalars()
    )
    assert len(acts) == 1


def test_coerce_on_hold_status_and_apply_without_crash(db_session: Session):
    """Workbook enrichment AI often emits status=on_hold — must not abort apply."""
    from app.services.enrichment_apply import (
        apply_enrichment_confirm,
        apply_field_update,
        coerce_universal_status,
    )

    assert coerce_universal_status("on_hold") == UniversalStatus.waiting_internal
    assert coerce_universal_status("waiting on customer") == UniversalStatus.waiting_external

    user, assignee = _user_and_assignee(db_session)
    obj = create_business_object(
        db_session,
        object_type=ObjectType.rfq,
        title="Hold me",
        owner_id=assignee.id,
        created_by=user.id,
    )
    db_session.flush()

    assert apply_field_update(db_session, obj, "status", "on_hold", changed_by=user.id)
    db_session.flush()
    assert obj.status == UniversalStatus.waiting_internal

    activity = Activity(
        object_id=obj.id,
        user_id=user.id,
        activity_type=ActivityType.note,
        source_type_val=SourceType.manual,
        description="on hold",
        original_text="Put RFQ on hold pending drawings",
        ai_interpretation={
            "summary": "On hold",
            "field_updates": [
                {"field": "status", "value": "on_hold", "confidence": 0.9},
                {"field": "next_action", "value": "Wait for drawings", "confidence": 0.9},
            ],
            "suggested_tasks": [],
            "commitments": [],
        },
    )
    db_session.add(activity)
    db_session.flush()

    applied = apply_enrichment_confirm(
        db_session,
        obj,
        activity,
        user_id=user.id,
        user_email=user.email,
        apply_field_updates=True,
        apply_tasks=False,
        apply_commitments=False,
        refresh_summary=False,
    )
    assert "status" in applied["field_updates"]
    assert "next_action" in applied["field_updates"]
    assert obj.next_action == "Wait for drawings"


def test_unknown_status_lands_in_type_status(db_session: Session):
    from app.services.enrichment_apply import apply_field_update

    user, assignee = _user_and_assignee(db_session)
    obj = create_business_object(
        db_session,
        object_type=ObjectType.rfq,
        title="Weird status",
        owner_id=assignee.id,
        created_by=user.id,
    )
    db_session.flush()
    prior = obj.status
    assert apply_field_update(
        db_session, obj, "status", "awaiting_finance_signoff_xyz", changed_by=user.id
    )
    db_session.flush()
    assert obj.status == prior
    assert obj.type_status == "awaiting_finance_signoff_xyz"
