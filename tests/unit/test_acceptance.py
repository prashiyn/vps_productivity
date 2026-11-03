"""Slice 11 — acceptance harness (docs/02 §9)."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy.orm import Session

from app.models.activity import (
    Activity,
    ClassificationFeedback,
    RawEmail,
)
from app.models.assignee import Assignee
from app.models.enums import (
    ActivityType,
    ObjectType,
    SourceType,
    TriageState,
    UniversalStatus,
)
from app.models.identity import AppUser
from app.services.acceptance import (
    ACTIONABLE_TYPES,
    backfill_missing_next_actions,
    criterion_capture,
    criterion_classification,
    criterion_conversational_update,
    criterion_management_visibility,
    criterion_next_action,
    criterion_ownership,
    criterion_status,
    criterion_traceability,
    default_next_action_for,
    ingest_health_report,
    run_acceptance_report,
    thresholds_payload,
)
from app.services.object_engine import create_business_object

_DOMAIN = "wct-accept-test.invalid"


def _user(db: Session) -> AppUser:
    u = AppUser(
        email=f"u-{uuid.uuid4()}@{_DOMAIN}",
        full_name="Accept User",
        role="manager",
        is_active=True,
    )
    db.add(u)
    db.flush()
    return u


def _assignee(db: Session, email: str | None = None) -> Assignee:
    a = Assignee(
        name="Owner",
        email=(email or f"a-{uuid.uuid4()}@{_DOMAIN}").lower(),
        source="manual",
        is_active=True,
    )
    db.add(a)
    db.flush()
    return a


def _raw(
    db: Session,
    *,
    state: str = "pending",
    triage: TriageState = TriageState.pending,
    object_id=None,
    days_ago: int = 0,
) -> RawEmail:
    now = datetime.now(timezone.utc)
    r = RawEmail(
        rfc_message_id=f"<{uuid.uuid4()}@accept.test>",
        subject="Accept test",
        body_text="hello",
        processing_state=state,
        triage_state=triage,
        object_id=object_id,
        received_at=now - timedelta(days=days_ago),
        created_at=now - timedelta(days=days_ago),
    )
    db.add(r)
    db.flush()
    return r


def test_default_next_action_and_create_fills_missing(db_session: Session):
    assert "RFQ" in default_next_action_for(ObjectType.rfq) or "response" in default_next_action_for(
        ObjectType.rfq
    ).lower()
    obj = create_business_object(
        db_session,
        object_type=ObjectType.information,
        title="FYI note",
        next_action=None,
    )
    db_session.flush()
    assert obj.next_action
    assert "reference" in obj.next_action.lower() or "action" in obj.next_action.lower()


def test_capture_rate_counts_object_or_review(db_session: Session):
    now = datetime.now(timezone.utc)
    before = criterion_capture(db_session, now=now, window_days=7, target=0.95)
    obj = create_business_object(
        db_session, object_type=ObjectType.rfq, title="Captured", next_action="Quote"
    )
    db_session.flush()
    _raw(db_session, state="linked", object_id=obj.id)
    _raw(db_session, state="review", triage=TriageState.needs_review)
    _raw(db_session, state="ignored")  # not relevant
    invisible = _raw(db_session, state="error")
    assert invisible.object_id is None

    result = criterion_capture(db_session, now=now, window_days=7, target=0.95)
    # Shared staging DB: assert deltas from our inserts only.
    assert result.detail["relevant"] == before.detail["relevant"] + 3
    assert result.detail["visible"] == before.detail["visible"] + 2
    assert result.detail["invisible"] == before.detail["invisible"] + 1


def test_classification_accuracy_on_labelled_sample(db_session: Session):
    user = _user(db_session)
    before = criterion_classification(db_session, target=0.90, min_sample=20)
    for i in range(22):
        db_session.add(
            ClassificationFeedback(
                predicted_type=ObjectType.rfq,
                predicted_conf=Decimal("0.9"),
                corrected_type=ObjectType.rfq if i < 20 else ObjectType.service_request,
                rejected=False,
                corrected_by=user.id,
            )
        )
    # Rejects should not affect accuracy
    db_session.add(
        ClassificationFeedback(
            predicted_type=None,
            corrected_type=None,
            rejected=True,
            corrected_by=user.id,
        )
    )
    db_session.flush()
    result = criterion_classification(db_session, target=0.90, min_sample=20)
    assert result.detail["labelled_sample"] == before.detail["labelled_sample"] + 22
    assert result.detail["correct"] == before.detail["correct"] + 20
    assert result.detail["incorrect"] == before.detail["incorrect"] + 2
    assert result.detail["rejected_ignore_feedback"] == before.detail[
        "rejected_ignore_feedback"
    ] + 1
    # With ≥20 labelled, rate must be computable
    assert result.actual is not None


def test_ownership_unowned_actionable_and_orphan(db_session: Session):
    user = _user(db_session)
    assignee = _assignee(db_session)
    create_business_object(
        db_session,
        object_type=ObjectType.rfq,
        title="Owned",
        owner_id=assignee.id,
        created_by=user.id,
    )
    create_business_object(
        db_session,
        object_type=ObjectType.rfq,
        title="Unowned actionable",
        owner_id=None,
        created_by=user.id,
    )
    create_business_object(
        db_session,
        object_type=ObjectType.information,
        title="Info unowned ok",
        owner_id=None,
        created_by=user.id,
    )
    db_session.flush()
    own = criterion_ownership(db_session)
    assert own.passed is True
    assert own.detail["unowned_queue"] >= 1
    assert ObjectType.information not in ACTIONABLE_TYPES


def test_status_and_next_action_invariants(db_session: Session):
    create_business_object(
        db_session, object_type=ObjectType.task, title="Has next", next_action="Do it"
    )
    # Force a missing next_action to test criterion (bypass create default)
    bad = create_business_object(
        db_session, object_type=ObjectType.task, title="Missing next", next_action="temp"
    )
    bad.next_action = ""
    db_session.flush()

    assert criterion_status(db_session).passed is True
    nxt = criterion_next_action(db_session)
    assert nxt.passed is False
    assert nxt.actual >= 1

    updated = backfill_missing_next_actions(db_session)
    db_session.flush()
    assert updated >= 1
    assert criterion_next_action(db_session).passed is True


def test_traceability_gmail_source_ref(db_session: Session):
    ok = create_business_object(
        db_session,
        object_type=ObjectType.rfq,
        title="Traced",
        source_type=SourceType.gmail,
        source_ref="raw-1",
    )
    missing = create_business_object(
        db_session,
        object_type=ObjectType.rfq,
        title="No source",
        source_type=SourceType.gmail,
        source_ref=None,
    )
    db_session.flush()
    assert ok.source_ref
    assert missing.source_ref is None or missing.source_ref == ""
    tr = criterion_traceability(db_session)
    assert tr.actual >= 1
    assert tr.passed is False


def test_management_and_conversational_criteria(db_session: Session):
    user = _user(db_session)
    obj = create_business_object(
        db_session,
        object_type=ObjectType.rfq,
        title="Overdue",
        due_at=datetime.now(timezone.utc) - timedelta(days=1),
        status=UniversalStatus.in_progress,
        created_by=user.id,
    )
    db_session.add(
        Activity(
            object_id=obj.id,
            user_id=user.id,
            activity_type=ActivityType.phone_call,
            source_type_val=SourceType.manual,
            description="Logged call",
            original_text="Spoke to customer about quote",
        )
    )
    db_session.flush()
    mgmt = criterion_management_visibility(db_session)
    assert mgmt.passed is True
    assert mgmt.detail["overdue"] >= 1
    conv = criterion_conversational_update(db_session)
    assert conv.passed is True
    assert conv.detail["enrichment_activities_with_original_text"] >= 1


def test_full_report_and_thresholds_and_health(db_session: Session):
    create_business_object(db_session, object_type=ObjectType.rfq, title="R")
    db_session.flush()
    th = thresholds_payload()
    assert th["ai_confidence_auto"] == 0.95
    assert th["acceptance_capture_target"] == 0.95
    assert th["recorded"] is True

    report = run_acceptance_report(db_session, backfill_next_actions=True)
    assert len(report["criteria"]) == 9  # 8 MVP + gmail_thread_uniqueness ops
    assert "all_passed" in report
    assert "mvp_passed" in report
    assert report["thresholds"]["acceptance_window_days"] == 7
    assert report["thresholds"]["near_duplicate_window_minutes"] == 30
    assert any(c["name"] == "gmail_thread_uniqueness" for c in report["criteria"])

    health = ingest_health_report(db_session)
    assert "auto_created" in health
    assert "window" in health
    assert health["thresholds"]["ai_confidence_suggest"] == 0.80

    from app.services.acceptance import invariants_payload

    inv = invariants_payload(db_session)
    assert "invariant_gmail_thread_uniqueness_ok" in inv
    assert inv["gmail_thread_multi_object_clusters"] == 0
