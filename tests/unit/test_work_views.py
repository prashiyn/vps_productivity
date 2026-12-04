"""Slice 7 — My Work bucketing + Control Tower preset reconcile map."""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.business_object import BusinessObject
from app.models.enums import ObjectType, UniversalStatus
from app.services.object_engine import create_business_object
from app.services.work_views import (
    CONTROL_TOWER_FILTERS,
    CONTROL_TOWER_PRESET_LINKS,
    apply_derived_preset,
    bucket_my_work_rows,
    day_bounds,
)


def test_day_bounds():
    now = datetime(2026, 10, 6, 15, 30, tzinfo=timezone.utc)
    start, end_today, end_week = day_bounds(now)
    assert start == datetime(2026, 10, 6, 0, 0, tzinfo=timezone.utc)
    assert end_today == datetime(2026, 10, 7, 0, 0, tzinfo=timezone.utc)
    assert end_week == datetime(2026, 10, 13, 0, 0, tzinfo=timezone.utc)


def test_bucket_my_work_rows():
    now = datetime(2026, 10, 6, 12, 0, tzinfo=timezone.utc)
    rows = [
        SimpleNamespace(
            due_at=datetime(2026, 10, 5, 10, 0, tzinfo=timezone.utc),
            status=UniversalStatus.in_progress,
        ),
        SimpleNamespace(
            due_at=datetime(2026, 10, 6, 18, 0, tzinfo=timezone.utc),
            status=UniversalStatus.new,
        ),
        SimpleNamespace(
            due_at=datetime(2026, 10, 8, 9, 0, tzinfo=timezone.utc),
            status=UniversalStatus.waiting_external,
        ),
        SimpleNamespace(due_at=None, status=UniversalStatus.assigned),
        SimpleNamespace(due_at=None, status=UniversalStatus.waiting_internal),
    ]
    buckets = bucket_my_work_rows(rows, now)
    assert len(buckets["overdue"]) == 1
    assert len(buckets["today"]) == 1
    assert len(buckets["this_week"]) == 1
    assert len(buckets["waiting"]) == 2
    assert len(buckets["new"]) == 2  # new + assigned


def test_control_tower_links_are_one_to_one():
    required = {
        "overdue",
        "due_today",
        "due_this_week",
        "unowned",
        "at_risk",
        "waiting_external",
        "waiting_internal",
        "waiting_supplier",
        "new_rfqs",
        "new_service",
        "new_supplier",
        "meetings_today",
        "meetings_this_week",
        "rfq_open",
        "rfq_awaiting_response",
        "rfq_overdue",
        "service_open",
        "service_critical",
        "service_overdue",
        "supplier_pending",
        "supplier_overdue",
    }
    assert required == set(CONTROL_TOWER_FILTERS.keys())
    assert CONTROL_TOWER_PRESET_LINKS == {k: k for k in CONTROL_TOWER_FILTERS}


def test_new_rfqs_preset_excludes_in_progress(db_session: Session):
    now = datetime(2026, 10, 11, 12, 0, tzinfo=timezone.utc)
    neu = create_business_object(
        db_session, object_type=ObjectType.rfq, title="New RFQ", next_action="Quote"
    )
    old = create_business_object(
        db_session, object_type=ObjectType.rfq, title="Old RFQ", next_action="Quote"
    )
    old.status = UniversalStatus.in_progress
    db_session.flush()

    q = apply_derived_preset(select(BusinessObject), "new_rfqs", now)
    assert q is not None
    ids = set(db_session.execute(q).scalars().all())
    assert neu in ids
    assert old not in ids
