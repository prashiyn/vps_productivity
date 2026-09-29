from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.security import CurrentUser, get_current_user
from app.models.business_object import BusinessObject
from app.models.enums import ObjectType, Priority, UniversalStatus
from app.schemas.api import BusinessObjectOut, ControlTowerOut, MyWorkBucket
from app.services.classification_label import classification_categories_for, follow_up_flags_for
from app.services.rbac import apply_visibility_filter
from app.services.workspace_filters import (
    apply_to_business_object_query,
    filter_objects_by_company,
    list_filter_mailboxes,
    parse_workspace_filters,
)

router = APIRouter(prefix="/api", tags=["views"])


def _serialize_many(db: Session, rows) -> list[BusinessObjectOut]:
    categories = classification_categories_for(db, [r.id for r in rows])
    follow_ups = follow_up_flags_for(db, [r.id for r in rows])
    out = []
    for r in rows:
        item = BusinessObjectOut.model_validate(r)
        item.classification_category = categories.get(r.id)
        item.is_follow_up = follow_ups.get(r.id, False)
        out.append(item)
    return out


@router.get("/workspace/mailboxes")
def workspace_mailboxes(
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    del user
    return {"mailboxes": list_filter_mailboxes(db)}


@router.get("/my-work", response_model=MyWorkBucket)
def my_work(
    company: str | None = Query(None),
    keyword: str | None = Query(None),
    from_date: date | None = Query(None),
    to_date: date | None = Query(None),
    mailbox: list[str] | None = Query(None),
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    if user.id is None:
        return MyWorkBucket(overdue=[], today=[], this_week=[], waiting=[], new=[])
    ws = parse_workspace_filters(
        company=company,
        keyword=keyword,
        from_date=from_date,
        to_date=to_date,
        mailbox=mailbox,
    )
    now = datetime.now(timezone.utc)
    start_today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    end_today = start_today + timedelta(days=1)
    end_week = start_today + timedelta(days=7)
    base = select(BusinessObject).where(
        (BusinessObject.owner_id == user.id) | (BusinessObject.next_action_owner_id == user.id),
        BusinessObject.status.notin_([UniversalStatus.completed, UniversalStatus.cancelled]),
    )
    base = apply_to_business_object_query(base, ws)
    all_rows = list(db.execute(base).scalars().all())
    all_rows = filter_objects_by_company(db, all_rows, ws.company)
    overdue, today, this_week, waiting, new = [], [], [], [], []
    for r in all_rows:
        if r.due_at and r.due_at < now:
            overdue.append(r)
        elif r.due_at and start_today <= r.due_at < end_today:
            today.append(r)
        elif r.due_at and r.due_at < end_week:
            this_week.append(r)
        if r.status in (UniversalStatus.waiting_external, UniversalStatus.waiting_internal):
            waiting.append(r)
        if r.status in (UniversalStatus.new, UniversalStatus.assigned, UniversalStatus.triage):
            new.append(r)
    # Cap each bucket so My Work stays snappy as the corpus grows.
    cap = 100
    return MyWorkBucket(
        overdue=_serialize_many(db, overdue[:cap]),
        today=_serialize_many(db, today[:cap]),
        this_week=_serialize_many(db, this_week[:cap]),
        waiting=_serialize_many(db, waiting[:cap]),
        new=_serialize_many(db, new[:cap]),
    )


@router.get("/control-tower", response_model=ControlTowerOut)
def control_tower(
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    now = datetime.now(timezone.utc)
    start_today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    end_today = start_today + timedelta(days=1)
    end_week = start_today + timedelta(days=7)

    def count(*clauses):
        q = apply_visibility_filter(select(func.count()).select_from(BusinessObject), user)
        for c in clauses:
            q = q.where(c)
        return int(db.execute(q).scalar() or 0)

    pipeline = db.execute(
        select(func.coalesce(func.sum(BusinessObject.estimated_value), 0)).where(
            BusinessObject.object_type == ObjectType.rfq,
            BusinessObject.status.notin_([UniversalStatus.completed, UniversalStatus.cancelled]),
        )
    ).scalar() or 0

    return ControlTowerOut(
        overdue=count(
            BusinessObject.due_at < now,
            BusinessObject.status.notin_([UniversalStatus.completed, UniversalStatus.cancelled]),
        ),
        due_today=count(BusinessObject.due_at >= start_today, BusinessObject.due_at < end_today),
        due_this_week=count(BusinessObject.due_at >= start_today, BusinessObject.due_at < end_week),
        new_rfqs=count(
            BusinessObject.object_type == ObjectType.rfq,
            BusinessObject.status.in_([UniversalStatus.new, UniversalStatus.triage]),
        ),
        new_service=count(
            BusinessObject.object_type == ObjectType.service_request,
            BusinessObject.status.in_([UniversalStatus.new, UniversalStatus.triage]),
        ),
        waiting_external=count(BusinessObject.status == UniversalStatus.waiting_external),
        waiting_internal=count(BusinessObject.status == UniversalStatus.waiting_internal),
        unowned=count(
            BusinessObject.owner_id.is_(None),
            BusinessObject.status.notin_([UniversalStatus.completed, UniversalStatus.cancelled]),
        ),
        at_risk=count(BusinessObject.is_at_risk.is_(True)),
        meetings_today=count(
            BusinessObject.object_type == ObjectType.meeting,
            BusinessObject.due_at >= start_today,
            BusinessObject.due_at < end_today,
        ),
        meetings_this_week=count(
            BusinessObject.object_type == ObjectType.meeting,
            BusinessObject.due_at >= start_today,
            BusinessObject.due_at < end_week,
        ),
        rfq_open=count(
            BusinessObject.object_type == ObjectType.rfq,
            BusinessObject.status.notin_([UniversalStatus.completed, UniversalStatus.cancelled]),
        ),
        rfq_pipeline_value=pipeline,
        service_open=count(
            BusinessObject.object_type == ObjectType.service_request,
            BusinessObject.status.notin_([UniversalStatus.completed, UniversalStatus.cancelled]),
        ),
        service_critical=count(
            BusinessObject.object_type == ObjectType.service_request,
            BusinessObject.priority == Priority.critical,
        ),
        supplier_pending=count(
            BusinessObject.object_type == ObjectType.supplier_quote,
            BusinessObject.status.notin_([UniversalStatus.completed, UniversalStatus.cancelled]),
        ),
    )
