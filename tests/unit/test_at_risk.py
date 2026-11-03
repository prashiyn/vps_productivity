"""At-risk derivation + Admin-configurable thresholds."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.models.details import RfqDetails
from app.models.enums import ObjectType, UniversalStatus
from app.services.at_risk import (
    AtRiskConfig,
    refresh_at_risk_flags,
    save_at_risk_config,
)
from app.services.object_engine import create_business_object


def test_at_risk_marks_overdue_and_clears(db_session: Session):
    now = datetime(2026, 10, 11, 12, 0, tzinfo=timezone.utc)
    overdue = create_business_object(
        db_session,
        object_type=ObjectType.rfq,
        title="Overdue RFQ",
        next_action="Quote",
    )
    overdue.due_at = now - timedelta(days=1)
    fresh = create_business_object(
        db_session,
        object_type=ObjectType.rfq,
        title="Fresh RFQ",
        next_action="Quote",
    )
    fresh.due_at = now + timedelta(days=10)
    db_session.flush()

    summary = refresh_at_risk_flags(
        db_session,
        now=now,
        config=AtRiskConfig(inactivity_days=365, waiting_external_days=365),
    )
    db_session.refresh(overdue)
    db_session.refresh(fresh)
    assert overdue.is_at_risk is True
    assert fresh.is_at_risk is False
    assert summary["at_risk"] >= 1

    overdue.due_at = now + timedelta(days=5)
    overdue.status = UniversalStatus.in_progress
    db_session.flush()
    refresh_at_risk_flags(
        db_session,
        now=now,
        config=AtRiskConfig(inactivity_days=365, waiting_external_days=365),
    )
    db_session.refresh(overdue)
    assert overdue.is_at_risk is False


def test_at_risk_inactivity_and_waiting(db_session: Session):
    now = datetime(2026, 10, 11, 12, 0, tzinfo=timezone.utc)
    stale = create_business_object(
        db_session,
        object_type=ObjectType.service_request,
        title="Stale service",
        next_action="Call",
    )
    # created_at is server default — force via SQL touch after create
    stale.created_at = now - timedelta(days=20)
    waiting = create_business_object(
        db_session,
        object_type=ObjectType.rfq,
        title="Waiting long",
        next_action="Wait",
    )
    waiting.status = UniversalStatus.waiting_external
    waiting.created_at = now - timedelta(days=10)
    db_session.flush()

    cfg = AtRiskConfig(inactivity_days=7, waiting_external_days=5, rfq_missing_info_near_days=1)
    refresh_at_risk_flags(db_session, now=now, config=cfg)
    db_session.refresh(stale)
    db_session.refresh(waiting)
    assert stale.is_at_risk is True
    assert waiting.is_at_risk is True


def test_at_risk_rfq_missing_info_near_deadline(db_session: Session):
    now = datetime(2026, 10, 11, 12, 0, tzinfo=timezone.utc)
    obj = create_business_object(
        db_session,
        object_type=ObjectType.rfq,
        title="Missing info RFQ",
        next_action="Clarify",
    )
    obj.due_at = now + timedelta(days=2)
    obj.created_at = now
    details = db_session.get(RfqDetails, obj.id)
    assert details is not None
    details.missing_information = ["drawing", "qty"]
    db_session.flush()

    refresh_at_risk_flags(
        db_session,
        now=now,
        config=AtRiskConfig(inactivity_days=365, waiting_external_days=365, rfq_missing_info_near_days=3),
    )
    db_session.refresh(obj)
    assert obj.is_at_risk is True


def test_save_at_risk_config_persists(db_session: Session):
    cfg = save_at_risk_config(
        db_session,
        AtRiskConfig(inactivity_days=14, waiting_external_days=3, rfq_missing_info_near_days=2),
    )
    assert cfg.inactivity_days == 14
    from app.services.at_risk import load_at_risk_config

    loaded = load_at_risk_config(db_session)
    assert loaded.inactivity_days == 14
    assert loaded.waiting_external_days == 3
