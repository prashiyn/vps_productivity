"""Phase 2 thread behaviour: waiting clock, tasks, follow-ups, commitments, history."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.service import commitments_from_payload
from app.models.activity import Activity, AuditLog, Commitment
from app.models.details import TaskDetails
from app.models.enums import ActivityType, CommitmentParty, ObjectType, TaskStatus, UniversalStatus
from app.services.at_risk import AtRiskConfig, refresh_at_risk_flags
from app.services.object_engine import change_status, create_business_object
from app.services.quotation_follow_up import set_follow_up_tag
from app.services.thread_phase2 import (
    create_child_task,
    list_audit,
    promote_follow_up,
    promote_task_to_next_action,
    schedule_follow_up,
    update_child_task,
)


def test_waiting_since_starts_and_clears(db_session: Session):
    obj = create_business_object(
        db_session, object_type=ObjectType.rfq, title="Wait clock", next_action="Quote"
    )
    change_status(db_session, obj, UniversalStatus.waiting_external)
    db_session.flush()
    assert obj.waiting_since is not None
    started = obj.waiting_since
    change_status(db_session, obj, UniversalStatus.waiting_internal)
    db_session.flush()
    assert obj.waiting_since is not None
    assert obj.waiting_since >= started
    change_status(db_session, obj, UniversalStatus.in_progress)
    db_session.flush()
    assert obj.waiting_since is None


def test_task_create_complete_and_promote(db_session: Session):
    parent = create_business_object(
        db_session, object_type=ObjectType.service_request, title="Case", next_action="Inspect"
    )
    child = create_child_task(
        db_session, parent, title="Call the site", due_at=None, assignee_id=None, changed_by=None
    )
    db_session.flush()
    created = db_session.execute(
        select(Activity).where(
            Activity.object_id == parent.id, Activity.activity_type == ActivityType.task_created
        )
    ).scalars().all()
    assert created
    audited = db_session.execute(
        select(AuditLog).where(AuditLog.entity_id == parent.id, AuditLog.field == "task_created")
    ).scalars().all()
    assert audited

    update_child_task(db_session, parent, child.id, task_status="done")
    db_session.flush()
    db_session.refresh(child)
    details = db_session.get(TaskDetails, child.id)
    assert details is not None
    assert details.task_status == TaskStatus.done
    assert child.status == UniversalStatus.completed
    done = db_session.execute(
        select(Activity).where(
            Activity.object_id == parent.id, Activity.activity_type == ActivityType.task_completed
        )
    ).scalars().all()
    assert done

    other = create_child_task(
        db_session, parent, title="Send the report", due_at=None, assignee_id=None, changed_by=None
    )
    promote_task_to_next_action(db_session, parent, other.id, changed_by=None)
    assert parent.next_action == "Send the report"
    history = list_audit(db_session, parent, field="next_action")
    assert history


def test_clearing_follow_up_tag_clears_the_date(db_session: Session):
    obj = create_business_object(
        db_session, object_type=ObjectType.rfq, title="Chase", next_action="Wait"
    )
    when = datetime(2026, 10, 20, tzinfo=timezone.utc)
    schedule_follow_up(
        db_session, obj, follow_up_at=when, note="Ask for the drawing", owner_id=None, changed_by=None
    )
    db_session.flush()
    assert obj.follow_up_at is not None
    assert obj.follow_up_note == "Ask for the drawing"
    commitments = db_session.execute(select(Commitment).where(Commitment.object_id == obj.id)).scalars().all()
    assert commitments == []

    set_follow_up_tag(db_session, obj, enabled=False, reason="manual")
    db_session.flush()
    assert obj.follow_up_at is None
    assert obj.follow_up_note is None


def test_follow_up_converts_to_a_task_without_a_commitment(db_session: Session):
    obj = create_business_object(
        db_session, object_type=ObjectType.rfq, title="Convert", next_action="Wait"
    )
    schedule_follow_up(
        db_session,
        obj,
        follow_up_at=datetime(2026, 10, 22, tzinfo=timezone.utc),
        note="Chase the quote",
        owner_id=None,
        changed_by=None,
    )
    child = promote_follow_up(db_session, obj, mode="task", changed_by=None)
    db_session.flush()
    assert child is not None
    assert child.title == "Chase the quote"
    assert obj.follow_up_at is None
    commitments = db_session.execute(select(Commitment).where(Commitment.object_id == obj.id)).scalars().all()
    assert commitments == []


def test_at_risk_includes_overdue_follow_up_and_vps_promise(db_session: Session):
    now = datetime(2026, 10, 21, 12, 0, tzinfo=timezone.utc)
    chase = create_business_object(
        db_session, object_type=ObjectType.rfq, title="Overdue chase", next_action="Call"
    )
    chase.created_at = now
    chase.follow_up_at = now - timedelta(days=1)
    promised = create_business_object(
        db_session, object_type=ObjectType.service_request, title="We promised", next_action="Ship"
    )
    promised.created_at = now
    db_session.add(
        Commitment(
            object_id=promised.id,
            party=CommitmentParty.vps,
            text="Send the spare by Friday",
            due_at=now - timedelta(hours=2),
            status="open",
        )
    )
    db_session.flush()
    refresh_at_risk_flags(
        db_session,
        now=now,
        config=AtRiskConfig(inactivity_days=365, waiting_external_days=365),
    )
    db_session.refresh(chase)
    db_session.refresh(promised)
    assert chase.is_at_risk is True
    assert promised.is_at_risk is True


def test_commitment_payload_keeps_only_concrete_promises():
    rows = commitments_from_payload(
        {
            "commitments": [
                {"party": "vps", "text": "We will send the quote Friday", "due": "2026-10-24"},
                {"party": "nope", "text": "ignored"},
                {"party": "customer", "text": "   "},
            ]
        },
        "test-model",
    )
    assert len(rows) == 1
    assert rows[0].party == "vps"
    assert rows[0].model_ref == "test-model"
