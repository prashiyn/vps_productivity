from datetime import date, datetime, timezone

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.security import CurrentUser, UserRole, get_current_user, require_roles
from app.models.business_object import BusinessObject
from app.models.details import TaskDetails
from app.models.enums import ObjectType, TaskStatus, UniversalStatus
from app.schemas.api import BusinessObjectOut, ControlTowerOut, MyWorkBucket
from app.services.classification_label import classification_categories_for, follow_up_flags_for, tags_for
from app.services.object_list_enrichment import enrich_many
from app.services.rbac import (
    apply_visibility_filter,
    is_manager,
    member_visibility_clause,
    task_object_ids_for_user,
)
from app.services.work_views import CONTROL_TOWER_FILTERS, bucket_my_work_rows
from app.services.workspace_filters import (
    apply_to_business_object_query,
    filter_objects_by_company,
    list_filter_mailboxes,
    parse_workspace_filters,
)

router = APIRouter(prefix="/api", tags=["views"])

_manage = require_roles(UserRole.admin, UserRole.manager)


def _serialize_many(db: Session, rows) -> list[BusinessObjectOut]:
    categories = classification_categories_for(db, [r.id for r in rows])
    follow_ups = follow_up_flags_for(db, [r.id for r in rows])
    tag_map = tags_for(db, [r.id for r in rows])
    outs = []
    for r in rows:
        item = BusinessObjectOut.model_validate(r)
        item.classification_category = categories.get(r.id) or r.primary_category
        item.summary_family = r.summary_family
        item.tags = tag_map.get(r.id, [])
        item.is_follow_up = follow_ups.get(r.id, False) or ("follow_up" in item.tags)
        outs.append(item)
    return enrich_many(db, rows, outs)


@router.get("/workspace/mailboxes")
def workspace_mailboxes(
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    if not is_manager(user):
        return {"mailboxes": []}
    return {"mailboxes": list_filter_mailboxes(db)}


@router.get("/my-work", response_model=MyWorkBucket)
def my_work(
    company: str | None = Query(None),
    keyword: str | None = Query(None),
    from_date: date | None = Query(None),
    to_date: date | None = Query(None),
    mailbox: list[str] | None = Query(None),
    owner: str | None = Query(None),
    due: str | None = Query(None),
    category: str | None = Query(None),
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    if user.id is None:
        return MyWorkBucket(
            overdue=[], today=[], this_week=[], waiting=[], new=[], tasks_assigned=[], follow_ups=[], items=[], categories=[]
        )
    # Members: no mailbox filter (docs/roles.md).
    mailboxes = None if not is_manager(user) else mailbox
    ws = parse_workspace_filters(
        company=company,
        keyword=keyword,
        from_date=from_date,
        to_date=to_date,
        mailbox=mailboxes,
        owner=owner,
        due=due,
    )
    now = datetime.now(timezone.utc)

    # Owned / next-action buckets (exclude pure task-assignee-only noise from buckets
    # by using owner + next_action_owner; tasks have their own section).
    from app.services.rbac import assignee_ids_for_email

    assignee_ids = assignee_ids_for_email(db, user.email)
    mine = BusinessObject.next_action_owner_id == user.id
    if assignee_ids:
        mine = mine | BusinessObject.owner_id.in_(assignee_ids)
    base = select(BusinessObject).where(
        mine,
        BusinessObject.status.notin_([UniversalStatus.completed, UniversalStatus.cancelled]),
    )
    base = apply_to_business_object_query(base, ws, now=now)
    all_rows = list(db.execute(base).scalars().all())
    all_rows = filter_objects_by_company(db, all_rows, ws.company)
    buckets = bucket_my_work_rows(all_rows, now)
    cap = 100

    # Tasks assigned to me (task_details.assignee_id).
    task_ids = task_object_ids_for_user(db, user.id)
    task_rows: list[BusinessObject] = []
    if task_ids:
        tq = select(BusinessObject).where(
            BusinessObject.id.in_(task_ids),
            BusinessObject.object_type == ObjectType.task,
            BusinessObject.status.notin_([UniversalStatus.completed, UniversalStatus.cancelled]),
        )
        tq = apply_to_business_object_query(tq, ws, now=now)
        task_rows = list(db.execute(tq).scalars().all())
        task_rows = filter_objects_by_company(db, task_rows, ws.company)
        # Prefer open task_status when present
        openish = []
        for row in task_rows:
            td = db.get(TaskDetails, row.id)
            if td and td.task_status in (TaskStatus.done, TaskStatus.cancelled):
                continue
            openish.append(row)
        task_rows = openish

    follow_owner = BusinessObject.follow_up_owner_id == user.id
    if assignee_ids:
        follow_owner = follow_owner | (
            BusinessObject.follow_up_owner_id.is_(None) & BusinessObject.owner_id.in_(assignee_ids)
        )
    fq = select(BusinessObject).where(
        follow_owner,
        BusinessObject.follow_up_at.is_not(None),
        BusinessObject.status.notin_([UniversalStatus.completed, UniversalStatus.cancelled]),
    )
    fq = apply_to_business_object_query(fq, ws, now=now)
    follow_rows = list(db.execute(fq).scalars().all())
    follow_rows = filter_objects_by_company(db, follow_rows, ws.company)
    follow_rows.sort(key=lambda r: (r.follow_up_at is None, r.follow_up_at or now))

    # Flat list for member table: all visible open objects.
    list_q = select(BusinessObject).where(
        member_visibility_clause(db, user)
        if not is_manager(user)
        else mine,
        BusinessObject.status.notin_([UniversalStatus.completed, UniversalStatus.cancelled]),
    )
    list_q = apply_to_business_object_query(list_q, ws, now=now)
    list_rows = list(db.execute(list_q).scalars().all())
    list_rows = filter_objects_by_company(db, list_rows, ws.company)
    list_rows.sort(key=lambda r: (r.due_at is None, r.due_at or now, r.code))

    cats_map = classification_categories_for(db, [r.id for r in list_rows])
    categories = sorted({c for c in cats_map.values() if c})
    if category:
        list_rows = [r for r in list_rows if cats_map.get(r.id) == category]

    return MyWorkBucket(
        overdue=_serialize_many(db, buckets["overdue"][:cap]),
        today=_serialize_many(db, buckets["today"][:cap]),
        this_week=_serialize_many(db, buckets["this_week"][:cap]),
        waiting=_serialize_many(db, buckets["waiting"][:cap]),
        new=_serialize_many(db, buckets["new"][:cap]),
        tasks_assigned=_serialize_many(db, task_rows[:cap]),
        follow_ups=_serialize_many(db, follow_rows[:cap]),
        items=_serialize_many(db, list_rows[:cap]),
        categories=categories,
    )


@router.get("/control-tower", response_model=ControlTowerOut)
def control_tower(
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(_manage),
):
    now = datetime.now(timezone.utc)

    def count(metric: str) -> int:
        clause = CONTROL_TOWER_FILTERS[metric](now)
        q = apply_visibility_filter(select(func.count()).select_from(BusinessObject), user, db)
        q = q.where(clause)
        return int(db.execute(q).scalar() or 0)

    pipeline = db.execute(
        select(func.coalesce(func.sum(BusinessObject.estimated_value), 0)).where(
            BusinessObject.object_type == ObjectType.rfq,
            BusinessObject.status.notin_(
                [UniversalStatus.completed, UniversalStatus.cancelled]
            ),
        )
    ).scalar() or 0

    return ControlTowerOut(
        overdue=count("overdue"),
        due_today=count("due_today"),
        due_this_week=count("due_this_week"),
        new_rfqs=count("new_rfqs"),
        new_service=count("new_service"),
        new_supplier=count("new_supplier"),
        waiting_external=count("waiting_external"),
        waiting_internal=count("waiting_internal"),
        waiting_supplier=count("waiting_supplier"),
        unowned=count("unowned"),
        at_risk=count("at_risk"),
        meetings_today=count("meetings_today"),
        meetings_this_week=count("meetings_this_week"),
        rfq_open=count("rfq_open"),
        rfq_awaiting_response=count("rfq_awaiting_response"),
        rfq_overdue=count("rfq_overdue"),
        rfq_pipeline_value=pipeline,
        service_open=count("service_open"),
        service_critical=count("service_critical"),
        service_overdue=count("service_overdue"),
        supplier_pending=count("supplier_pending"),
        supplier_overdue=count("supplier_overdue"),
    )


@router.get("/assignable-users")
def assignable_users(
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    """Active login users, for task assignee and follow-up owner."""
    from app.models.identity import AppUser

    rows = db.execute(
        select(AppUser).where(AppUser.is_active.is_(True)).order_by(AppUser.full_name)
    ).scalars().all()
    return [{"id": str(row.id), "full_name": row.full_name, "email": row.email} for row in rows]


@router.get("/waiting")
def waiting_register(
    direction: str | None = Query(None),
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    """Waiting register. direction=external|internal|supplier matches Control Tower tiles."""
    from app.services.thread_phase2 import serialize_waiting, waiting_rows
    from app.services.work_views import CONTROL_TOWER_FILTERS

    now = datetime.now(timezone.utc)
    rows = waiting_rows(db, now=now)
    if direction in {"external", "internal", "supplier"}:
        metric = "waiting_supplier" if direction == "supplier" else f"waiting_{direction}"
        clause = CONTROL_TOWER_FILTERS[metric](now)
        allowed = set(
            db.execute(
                apply_visibility_filter(select(BusinessObject.id), user, db).where(clause)
            ).scalars().all()
        )
        rows = [row for row in rows if row.id in allowed]
    else:
        visible = set(
            db.execute(apply_visibility_filter(select(BusinessObject.id), user, db)).scalars().all()
        )
        rows = [row for row in rows if row.id in visible]
    items = serialize_waiting(db, rows, now=now)
    return {
        "external": [item for item in items if item["status"] == "waiting_external"],
        "internal": [item for item in items if item["status"] == "waiting_internal"],
        "supplier": [
            item for item in items if item["object_type"] == "supplier_quote" or item["waiting_on"] == "supplier"
        ],
        "items": items,
    }


@router.get("/promises")
def promise_views(
    side: str = Query("both"),
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    """What did we promise (vps) and what did they promise (customer/supplier)."""
    from app.services.thread_phase2 import promise_rows

    def pack(party: str) -> list[dict]:
        packed = []
        for commitment, obj in promise_rows(db, party=party):
            if not is_manager(user):
                from app.services.rbac import user_can_view_object

                if not user_can_view_object(db, user, obj):
                    continue
            packed.append(
                {
                    "id": str(commitment.id),
                    "object_id": str(obj.id),
                    "code": obj.code,
                    "title": obj.title,
                    "party": commitment.party.value,
                    "text": commitment.text,
                    "due_at": commitment.due_at.isoformat() if commitment.due_at else None,
                    "status": commitment.status,
                }
            )
        return packed

    ours = pack("vps") if side in {"vps", "both"} else []
    theirs = pack("theirs") if side in {"theirs", "both"} else []
    return {"ours": ours, "theirs": theirs}
