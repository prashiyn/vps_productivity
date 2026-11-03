"""Slice 10 — digests + critical-only alerts (docs/02 §8)."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.activity import Notification
from app.models.assignee import Assignee
from app.models.enums import ObjectType, Priority, UniversalStatus, UserRole
from app.models.identity import AppUser
from app.services.notifications import (
    KIND_CRITICAL_OVERDUE_RFQ,
    KIND_CRITICAL_SERVICE,
    KIND_CRITICAL_UNASSIGNED,
    KIND_DIGEST,
    KIND_DIGEST_MGMT,
    evaluate_critical_for_object,
    management_digest_counts,
    run_daily_digests,
    run_digest_notify_job,
    scan_critical_alerts,
    user_digest_counts,
)
from app.services.object_engine import change_owner, change_priority, create_business_object

_DOMAIN = "wct-notif-test.invalid"


def _user(
    db: Session,
    *,
    role: str = "member",
    email: str | None = None,
    name: str = "User",
) -> AppUser:
    u = AppUser(
        email=email or f"u-{uuid.uuid4()}@{_DOMAIN}",
        full_name=name,
        role=UserRole(role),
        is_active=True,
    )
    db.add(u)
    db.flush()
    return u


def _assignee(db: Session, email: str, name: str = "Owner") -> Assignee:
    a = Assignee(name=name, email=email.lower(), source="manual", is_active=True)
    db.add(a)
    db.flush()
    return a


def test_user_digest_uses_assignee_not_app_user_id(db_session: Session):
    user = _user(db_session, email=f"owner-{uuid.uuid4()}@{_DOMAIN}")
    assignee = _assignee(db_session, user.email, name="Owner Local")
    # Fixed mid-morning so "due today" is still in the future (not also overdue).
    now = datetime.now(timezone.utc).replace(hour=10, minute=0, second=0, microsecond=0)
    create_business_object(
        db_session,
        object_type=ObjectType.rfq,
        title="Overdue RFQ",
        owner_id=assignee.id,
        status=UniversalStatus.in_progress,
        due_at=now - timedelta(days=2),
        created_by=user.id,
    )
    create_business_object(
        db_session,
        object_type=ObjectType.rfq,
        title="New RFQ",
        owner_id=assignee.id,
        status=UniversalStatus.triage,
        created_by=user.id,
    )
    create_business_object(
        db_session,
        object_type=ObjectType.rfq,
        title="Waiting customer",
        owner_id=assignee.id,
        status=UniversalStatus.waiting_external,
        created_by=user.id,
    )
    create_business_object(
        db_session,
        object_type=ObjectType.task,
        title="Due today",
        owner_id=assignee.id,
        status=UniversalStatus.in_progress,
        due_at=now.replace(hour=16),
        created_by=user.id,
    )
    db_session.flush()

    counts = user_digest_counts(db_session, user, now=now)
    assert counts.overdue == 1
    assert counts.due_today == 1
    assert counts.new_rfqs == 1
    assert counts.customer_responses_pending == 1
    assert "overdue" in counts.body()
    assert "due today" in counts.body()


def test_management_digest_includes_critical_service_and_waiting(db_session: Session):
    user = _user(db_session, role="manager")
    now = datetime.now(timezone.utc)
    create_business_object(
        db_session,
        object_type=ObjectType.service_request,
        title="Critical pump down",
        priority=Priority.critical,
        status=UniversalStatus.in_progress,
        created_by=user.id,
    )
    create_business_object(
        db_session,
        object_type=ObjectType.rfq,
        title="Unowned",
        status=UniversalStatus.triage,
        created_by=user.id,
    )
    create_business_object(
        db_session,
        object_type=ObjectType.information,
        title="Waiting ext",
        status=UniversalStatus.waiting_external,
        created_by=user.id,
    )
    db_session.flush()

    mgmt = management_digest_counts(db_session, now=now)
    assert mgmt.critical_service >= 1
    assert mgmt.unowned >= 1
    assert mgmt.waiting_external >= 1
    body = mgmt.body()
    assert "critical service" in body
    assert "waiting" in body
    assert "Pipeline" in body


def test_daily_digest_skips_empty_personal(db_session: Session):
    member = _user(db_session, role="member")
    manager = _user(db_session, role="manager")
    result = run_daily_digests(db_session)
    db_session.flush()

    member_notes = (
        db_session.execute(
            select(Notification).where(Notification.user_id == member.id)
        )
        .scalars()
        .all()
    )
    manager_notes = (
        db_session.execute(
            select(Notification).where(Notification.user_id == manager.id)
        )
        .scalars()
        .all()
    )
    assert all(n.kind != KIND_DIGEST for n in member_notes)
    assert any(n.kind == KIND_DIGEST_MGMT for n in manager_notes)
    assert result["management_digests"] >= 1


def test_critical_service_and_unassigned_and_overdue_rfq(db_session: Session):
    manager = _user(db_session, role="manager", email=f"mgr-{uuid.uuid4()}@{_DOMAIN}")
    now = datetime.now(timezone.utc)

    svc = create_business_object(
        db_session,
        object_type=ObjectType.service_request,
        title="Critical service",
        priority=Priority.critical,
        status=UniversalStatus.in_progress,
        created_by=manager.id,
    )
    unowned = create_business_object(
        db_session,
        object_type=ObjectType.task,
        title="Unassigned critical",
        priority=Priority.critical,
        status=UniversalStatus.triage,
        created_by=manager.id,
    )
    rfq = create_business_object(
        db_session,
        object_type=ObjectType.rfq,
        title="Overdue RFQ",
        priority=Priority.high,
        status=UniversalStatus.in_progress,
        due_at=now - timedelta(days=1),
        owner_id=None,
        created_by=manager.id,
    )
    db_session.flush()

    # Clear any create-time alerts then re-evaluate explicitly for assertions
    for n in db_session.execute(select(Notification)).scalars():
        db_session.delete(n)
    db_session.flush()

    n1 = evaluate_critical_for_object(db_session, svc, now=now)
    n2 = evaluate_critical_for_object(db_session, unowned, now=now)
    n3 = evaluate_critical_for_object(db_session, rfq, now=now)
    db_session.flush()
    assert n1 >= 1 and n2 >= 1 and n3 >= 1

    kinds = {
        n.kind
        for n in db_session.execute(
            select(Notification).where(Notification.user_id == manager.id)
        ).scalars()
    }
    assert KIND_CRITICAL_SERVICE in kinds
    assert KIND_CRITICAL_UNASSIGNED in kinds
    assert KIND_CRITICAL_OVERDUE_RFQ in kinds


def test_critical_dedup_no_duplicate_unread(db_session: Session):
    manager = _user(db_session, role="manager")
    obj = create_business_object(
        db_session,
        object_type=ObjectType.service_request,
        title="Critical once",
        priority=Priority.critical,
        status=UniversalStatus.in_progress,
        created_by=manager.id,
    )
    db_session.flush()
    # create_business_object already fired evaluate_critical_for_object
    existing = (
        db_session.execute(
            select(Notification).where(
                Notification.object_id == obj.id,
                Notification.kind == KIND_CRITICAL_SERVICE,
                Notification.is_read.is_(False),
            )
        )
        .scalars()
        .all()
    )
    assert len(existing) >= 1
    second = evaluate_critical_for_object(db_session, obj)
    db_session.flush()
    assert second == 0
    after = (
        db_session.execute(
            select(Notification).where(
                Notification.object_id == obj.id,
                Notification.kind == KIND_CRITICAL_SERVICE,
                Notification.is_read.is_(False),
            )
        )
        .scalars()
        .all()
    )
    assert len(after) == len(existing)
    mgr_count = [n for n in after if n.user_id == manager.id]
    assert len(mgr_count) == 1


def test_scan_critical_backstop_deduped(db_session: Session):
    manager = _user(db_session, role="manager")
    create_business_object(
        db_session,
        object_type=ObjectType.service_request,
        title="Scan critical",
        priority=Priority.critical,
        created_by=manager.id,
    )
    db_session.flush()
    # wipe create-time
    for n in db_session.execute(select(Notification)).scalars():
        db_session.delete(n)
    db_session.flush()

    a = scan_critical_alerts(db_session)
    b = scan_critical_alerts(db_session)
    assert a >= 1
    assert b == 0


def test_priority_change_triggers_immediate_critical(db_session: Session):
    manager = _user(db_session, role="manager")
    obj = create_business_object(
        db_session,
        object_type=ObjectType.service_request,
        title="Escalate me",
        priority=Priority.medium,
        status=UniversalStatus.in_progress,
        created_by=manager.id,
    )
    db_session.flush()
    for n in db_session.execute(select(Notification)).scalars():
        db_session.delete(n)
    db_session.flush()

    change_priority(db_session, obj, Priority.critical, changed_by=manager.id)
    db_session.flush()

    notes = (
        db_session.execute(
            select(Notification).where(
                Notification.kind == KIND_CRITICAL_SERVICE,
                Notification.object_id == obj.id,
            )
        )
        .scalars()
        .all()
    )
    assert len(notes) >= 1


def test_assigning_owner_clears_need_for_new_unassigned_alert(db_session: Session):
    manager = _user(db_session, role="manager")
    assignee = _assignee(db_session, f"a-{uuid.uuid4()}@{_DOMAIN}")
    obj = create_business_object(
        db_session,
        object_type=ObjectType.task,
        title="Needs owner",
        priority=Priority.critical,
        status=UniversalStatus.triage,
        created_by=manager.id,
    )
    db_session.flush()
    assert obj.owner_id is None

    change_owner(db_session, obj, assignee.id, changed_by=manager.id)
    db_session.flush()
    assert obj.owner_id == assignee.id

    # After assign, evaluate should not create NEW unassigned alerts
    before = len(
        db_session.execute(
            select(Notification).where(Notification.kind == KIND_CRITICAL_UNASSIGNED)
        )
        .scalars()
        .all()
    )
    evaluate_critical_for_object(db_session, obj)
    db_session.flush()
    after = len(
        db_session.execute(
            select(Notification).where(Notification.kind == KIND_CRITICAL_UNASSIGNED)
        )
        .scalars()
        .all()
    )
    assert after == before


def test_full_digest_job_returns_counts(db_session: Session):
    _user(db_session, role="manager")
    result = run_digest_notify_job(db_session)
    assert result["status"] == "ok"
    assert "personal_digests" in result
    assert "management_digests" in result
    assert "critical_created" in result
