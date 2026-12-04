"""Quotation-sent eligibility for RFQ type and RFQ/INQUIRY classification labels."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.models.activity import Activity
from app.models.details import RfqDetails
from app.models.enums import ActivityType, ObjectType, SourceType, UniversalStatus
from app.models.identity import AppUser
from app.services.object_engine import create_business_object
from app.services.quotation_follow_up import (
    is_quotations_object,
    mark_quotation_sent,
)

_TEST_EMAIL_DOMAIN = "wct-test.invalid"


def _user(db: Session) -> AppUser:
    user = AppUser(
        email=f"quote-{uuid.uuid4()}@{_TEST_EMAIL_DOMAIN}",
        full_name="Quote Tester",
        role="member",
    )
    db.add(user)
    db.flush()
    return user


def _label(db: Session, obj_id: uuid.UUID, category: str) -> None:
    db.add(
        Activity(
            object_id=obj_id,
            activity_type=ActivityType.ai_action,
            source_type_val=SourceType.system,
            description=f"Classified: {category}",
            ai_interpretation={
                "classification": {
                    "primary_category": category,
                    "confidence": 0.9,
                    "source": "model",
                }
            },
            occurred_at=datetime.now(timezone.utc),
        )
    )
    db.flush()


def test_is_quotations_object_by_type(db_session: Session):
    user = _user(db_session)
    obj = create_business_object(
        db_session,
        object_type=ObjectType.rfq,
        title="Typed RFQ",
        created_by=user.id,
    )
    db_session.flush()
    assert is_quotations_object(db_session, obj) is True


def test_is_quotations_object_by_inquiry_label_on_information(db_session: Session):
    user = _user(db_session)
    obj = create_business_object(
        db_session,
        object_type=ObjectType.information,
        title="Mis-typed inquiry",
        created_by=user.id,
    )
    db_session.flush()
    assert is_quotations_object(db_session, obj) is False
    _label(db_session, obj.id, "INQUIRY")
    assert is_quotations_object(db_session, obj) is True


def test_mark_quotation_sent_promotes_information_inquiry(db_session: Session):
    user = _user(db_session)
    obj = create_business_object(
        db_session,
        object_type=ObjectType.information,
        title="Vacuum lines inquiry",
        status=UniversalStatus.triage,
        created_by=user.id,
    )
    db_session.flush()
    code_before = obj.code
    _label(db_session, obj.id, "INQUIRY")

    ok = mark_quotation_sent(db_session, obj, source="manual", changed_by=user.id)
    db_session.flush()

    assert ok is True
    assert obj.object_type == ObjectType.rfq
    assert obj.code == code_before  # code stays INF-…; type aligns for details
    assert obj.status == UniversalStatus.waiting_external
    details = db_session.get(RfqDetails, obj.id)
    assert details is not None
    assert details.quotation_sent_at is not None


def test_mark_quotation_sent_rejects_non_quotations(db_session: Session):
    user = _user(db_session)
    obj = create_business_object(
        db_session,
        object_type=ObjectType.information,
        title="Internal note",
        created_by=user.id,
    )
    db_session.flush()
    _label(db_session, obj.id, "INFORMATION")

    ok = mark_quotation_sent(db_session, obj, source="manual", changed_by=user.id)
    assert ok is False
    assert obj.object_type == ObjectType.information
    assert db_session.get(RfqDetails, obj.id) is None
