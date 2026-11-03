"""Slice 4 DoD: bulk-accept writes classification_feedback + activity."""

from __future__ import annotations

import uuid
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import CurrentUser, UserRole
from app.models.activity import Activity, ClassificationFeedback, RawEmail
from app.models.assignee import Assignee
from app.models.enums import ObjectType, TriageState, UniversalStatus
from app.models.identity import AppUser
from app.schemas.api import BulkClassifyIn, BulkClassifyItem
from app.services.object_engine import create_business_object


def test_bulk_accept_writes_feedback_and_activity(db_session: Session, monkeypatch):
    from app.api import triage as triage_api
    from app.core import config as config_mod

    user = AppUser(
        email=f"mgr-{uuid.uuid4().hex[:8]}@vpstechnics.in",
        full_name="Mgr",
        role="manager",
    )
    db_session.add(user)
    db_session.flush()

    obj = create_business_object(
        db_session,
        object_type=ObjectType.rfq,
        title="Bulk RFQ",
        next_action="Quote",
        created_by=user.id,
    )
    obj.ai_confidence = Decimal("0.97")
    obj.status = UniversalStatus.new
    raw = RawEmail(
        subject="RFQ",
        from_email="buyer@acme.example",
        processing_state="classified",
        triage_state=TriageState.pending,
        object_id=obj.id,
    )
    db_session.add(raw)
    db_session.flush()

    class _S:
        ai_confidence_auto = 0.95

    monkeypatch.setattr(config_mod, "get_settings", lambda: _S())

    cu = CurrentUser(
        id=user.id, email=user.email, full_name=user.full_name, role=UserRole.manager
    )
    result = triage_api.bulk_accept(ids=[raw.id], db=db_session, user=cu)
    assert result["accepted"] == 1

    db_session.refresh(raw)
    assert raw.triage_state == TriageState.accepted
    fb = db_session.execute(
        select(ClassificationFeedback).where(ClassificationFeedback.raw_email_id == raw.id)
    ).scalars().all()
    assert len(fb) == 1
    assert fb[0].rejected is False
    acts = db_session.execute(
        select(Activity).where(
            Activity.object_id == obj.id,
            Activity.description == "Triage bulk_accept",
        )
    ).scalars().all()
    assert len(acts) == 1


def test_bulk_classify_saves_owner_and_leaves_needs_review(db_session: Session):
    from app.api import triage as triage_api

    user = AppUser(
        email=f"mgr-{uuid.uuid4().hex[:8]}@vpstechnics.in",
        full_name="Mgr",
        role="manager",
    )
    owner = Assignee(
        name="Owner",
        email=f"owner-{uuid.uuid4().hex[:8]}@vpstechnics.in",
        source="manual",
        is_active=True,
    )
    db_session.add_all([user, owner])
    db_session.flush()

    raw = RawEmail(
        subject="Needs a category",
        from_email="buyer@acme.example",
        processing_state="pending",
        triage_state=TriageState.pending,
    )
    db_session.add(raw)
    db_session.flush()

    cu = CurrentUser(
        id=user.id, email=user.email, full_name=user.full_name, role=UserRole.manager
    )
    result = triage_api.bulk_classify(
        body=BulkClassifyIn(
            items=[
                BulkClassifyItem(
                    raw_email_id=raw.id,
                    classification_category="RFQ",
                    owner_id=owner.id,
                )
            ]
        ),
        db=db_session,
        user=cu,
    )
    assert result["failed"] == 0
    assert result["classified"] == 1

    db_session.refresh(raw)
    from app.models.business_object import BusinessObject

    obj = db_session.get(BusinessObject, raw.object_id)
    assert obj is not None
    assert obj.primary_category == "RFQ"
    assert obj.classifier_version == "manual"
    assert obj.owner_id == owner.id
    assert obj.ai_confidence is None
    assert (
        triage_api._confidence_bucket(
            raw,
            "RFQ",
            None,
            auto=0.95,
            suggest=0.80,
            manual=obj.classifier_version == "manual",
        )
        == "pre_confirmed"
    )


def test_bulk_classify_keeps_suggested_band(db_session: Session):
    from app.api import triage as triage_api
    from app.models.business_object import BusinessObject

    user = AppUser(
        email=f"mgr-{uuid.uuid4().hex[:8]}@vpstechnics.in",
        full_name="Mgr",
        role="manager",
    )
    db_session.add(user)
    db_session.flush()
    obj = create_business_object(
        db_session,
        object_type=ObjectType.rfq,
        title="Suggested RFQ",
        next_action="Quote",
        created_by=user.id,
    )
    obj.ai_confidence = Decimal("0.90")
    obj.primary_category = "RFQ"
    raw = RawEmail(
        subject="Suggested",
        from_email="buyer@acme.example",
        processing_state="classified",
        triage_state=TriageState.pending,
        object_id=obj.id,
    )
    db_session.add(raw)
    db_session.flush()

    cu = CurrentUser(
        id=user.id, email=user.email, full_name=user.full_name, role=UserRole.manager
    )
    result = triage_api.bulk_classify(
        body=BulkClassifyIn(
            items=[
                BulkClassifyItem(
                    raw_email_id=raw.id,
                    classification_category="INQUIRY",
                )
            ]
        ),
        db=db_session,
        user=cu,
    )
    assert result["failed"] == 0
    db_session.refresh(obj)
    assert obj.classifier_version == "manual"
    assert float(obj.ai_confidence) == 0.90
    assert (
        triage_api._confidence_bucket(
            raw,
            obj.primary_category,
            float(obj.ai_confidence),
            auto=0.95,
            suggest=0.80,
            manual=True,
        )
        == "suggested"
    )
    assert db_session.get(BusinessObject, obj.id) is not None
