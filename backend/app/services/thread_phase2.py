"""Phase 2 thread work: tasks, dated follow-ups, waiting register, commitments, history.

The LLM never writes these rows. Callers pass already-confirmed values.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.activity import Activity, AuditLog, Commitment
from app.models.business_object import BusinessObject
from app.models.details import TaskDetails
from app.models.enums import (
    ActivityType,
    CommitmentParty,
    ObjectType,
    SourceType,
    TaskStatus,
    UniversalStatus,
)
from app.models.identity import AppUser
from app.services import object_engine
from app.services.object_list_enrichment import assignees_by_id

_OPEN = (UniversalStatus.completed, UniversalStatus.cancelled)


def _audit(
    db: Session,
    obj: BusinessObject,
    field: str,
    old: Any,
    new: Any,
    *,
    changed_by: uuid.UUID | None,
    reason: str,
) -> None:
    object_engine.write_audit(
        db,
        entity="business_object",
        entity_id=obj.id,
        field=field,
        old=old,
        new=new,
        changed_by=changed_by,
        reason=reason,
    )


def _require_user(db: Session, user_id: uuid.UUID | None) -> None:
    if user_id is None:
        return
    row = db.get(AppUser, user_id)
    if row is None or not row.is_active:
        raise ValueError("Unknown or inactive user")


def sync_dated_follow_up(
    db: Session,
    obj: BusinessObject,
    *,
    enabled: bool,
    changed_by: uuid.UUID | None,
) -> None:
    """Keep the dated columns in step with the follow_up tag. Does not touch the tag itself."""
    if not enabled:
        clear_follow_up_schedule(db, obj, changed_by=changed_by)
        return
    if obj.follow_up_at is not None:
        return
    when = obj.due_at or (datetime.now(timezone.utc) + timedelta(days=3))
    _audit(db, obj, "follow_up_at", None, when, changed_by=changed_by, reason="follow_up_tag")
    obj.follow_up_at = when
    if obj.follow_up_owner_id is None and changed_by is not None:
        _audit(
            db, obj, "follow_up_owner_id", None, changed_by, changed_by=changed_by, reason="follow_up_tag"
        )
        obj.follow_up_owner_id = changed_by


def clear_follow_up_schedule(
    db: Session,
    obj: BusinessObject,
    *,
    changed_by: uuid.UUID | None,
) -> None:
    if obj.follow_up_at is not None:
        _audit(
            db, obj, "follow_up_at", obj.follow_up_at, None, changed_by=changed_by, reason="follow_up_cleared"
        )
        obj.follow_up_at = None
    if obj.follow_up_note:
        _audit(
            db,
            obj,
            "follow_up_note",
            obj.follow_up_note,
            None,
            changed_by=changed_by,
            reason="follow_up_cleared",
        )
        obj.follow_up_note = None
    if obj.follow_up_owner_id is not None:
        _audit(
            db,
            obj,
            "follow_up_owner_id",
            obj.follow_up_owner_id,
            None,
            changed_by=changed_by,
            reason="follow_up_cleared",
        )
        obj.follow_up_owner_id = None


def schedule_follow_up(
    db: Session,
    obj: BusinessObject,
    *,
    follow_up_at: datetime,
    note: str | None,
    owner_id: uuid.UUID | None,
    changed_by: uuid.UUID | None,
) -> None:
    """Set the schedule, then ensure the follow_up tag is on. Does not create a commitment."""
    _require_user(db, owner_id)
    if follow_up_at.tzinfo is None:
        follow_up_at = follow_up_at.replace(tzinfo=timezone.utc)
    if obj.follow_up_at != follow_up_at:
        _audit(
            db,
            obj,
            "follow_up_at",
            obj.follow_up_at,
            follow_up_at,
            changed_by=changed_by,
            reason="follow_up_scheduled",
        )
        obj.follow_up_at = follow_up_at
    cleaned = (note or "").strip() or None
    if obj.follow_up_note != cleaned:
        _audit(
            db,
            obj,
            "follow_up_note",
            obj.follow_up_note,
            cleaned,
            changed_by=changed_by,
            reason="follow_up_scheduled",
        )
        obj.follow_up_note = cleaned
    if obj.follow_up_owner_id != owner_id:
        _audit(
            db,
            obj,
            "follow_up_owner_id",
            obj.follow_up_owner_id,
            owner_id,
            changed_by=changed_by,
            reason="follow_up_scheduled",
        )
        obj.follow_up_owner_id = owner_id
    from app.services.quotation_follow_up import set_follow_up_tag

    set_follow_up_tag(
        db,
        obj,
        enabled=True,
        reason="follow_up_scheduled",
        changed_by=changed_by,
        source=SourceType.manual,
    )


def promote_follow_up(
    db: Session,
    obj: BusinessObject,
    *,
    mode: str,
    changed_by: uuid.UUID | None,
) -> BusinessObject | None:
    text = (obj.follow_up_note or "Follow up").strip()
    if mode == "next_action":
        object_engine.update_load_bearing_field(
            db, obj, "next_action", text, changed_by=changed_by, reason="follow_up_promoted"
        )
        return None
    if mode != "task":
        raise ValueError("mode must be next_action or task")
    child = create_child_task(
        db,
        obj,
        title=text,
        due_at=obj.follow_up_at,
        assignee_id=obj.follow_up_owner_id,
        changed_by=changed_by,
    )
    from app.services.quotation_follow_up import set_follow_up_tag

    set_follow_up_tag(
        db,
        obj,
        enabled=False,
        reason="follow_up_converted_to_task",
        changed_by=changed_by,
        source=SourceType.manual,
    )
    return child


def _child_task(db: Session, parent: BusinessObject, task_id: uuid.UUID) -> tuple[BusinessObject, TaskDetails]:
    child = db.get(BusinessObject, task_id)
    details = db.get(TaskDetails, task_id)
    if (
        child is None
        or details is None
        or child.object_type != ObjectType.task
        or details.parent_object_id != parent.id
    ):
        raise ValueError("Task is not on this thread")
    return child, details


def create_child_task(
    db: Session,
    parent: BusinessObject,
    *,
    title: str,
    due_at: datetime | None,
    assignee_id: uuid.UUID | None,
    changed_by: uuid.UUID | None,
) -> BusinessObject:
    cleaned = title.strip()
    if not cleaned:
        raise ValueError("Task title is required")
    _require_user(db, assignee_id)
    if due_at is not None and due_at.tzinfo is None:
        due_at = due_at.replace(tzinfo=timezone.utc)
    child = object_engine.create_business_object(
        db,
        object_type=ObjectType.task,
        title=cleaned,
        due_at=due_at,
        source_type=SourceType.manual,
        details={
            "parent_object_id": parent.id,
            "assignee_id": assignee_id,
            "task_status": TaskStatus.open,
        },
        created_by=changed_by,
    )
    db.add(
        Activity(
            object_id=parent.id,
            user_id=changed_by,
            activity_type=ActivityType.task_created,
            source_type_val=SourceType.manual,
            description=f"Created task {child.code}: {cleaned}",
        )
    )
    _audit(db, parent, "task_created", None, child.code, changed_by=changed_by, reason="task_created")
    return child


def update_child_task(
    db: Session,
    parent: BusinessObject,
    task_id: uuid.UUID,
    *,
    title: str | None = None,
    due_at: datetime | None = None,
    due_set: bool = False,
    assignee_id: uuid.UUID | None = None,
    assignee_set: bool = False,
    task_status: str | None = None,
    blocked_reason: str | None = None,
    changed_by: uuid.UUID | None = None,
) -> BusinessObject:
    child, details = _child_task(db, parent, task_id)
    if title is not None and title.strip() and title.strip() != child.title:
        object_engine.update_load_bearing_field(
            db, child, "title", title.strip(), changed_by=changed_by, reason="task_edited"
        )
    if due_set:
        parsed = due_at
        if parsed is not None and parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        object_engine.change_due(db, child, parsed, changed_by=changed_by)
    if assignee_set:
        _require_user(db, assignee_id)
        if details.assignee_id != assignee_id:
            _audit(
                db,
                child,
                "assignee_id",
                details.assignee_id,
                assignee_id,
                changed_by=changed_by,
                reason="task_edited",
            )
            details.assignee_id = assignee_id
    if task_status:
        _set_task_status(
            db,
            parent,
            child,
            details,
            task_status,
            blocked_reason=blocked_reason,
            changed_by=changed_by,
        )
    return child


def _set_task_status(
    db: Session,
    parent: BusinessObject,
    child: BusinessObject,
    details: TaskDetails,
    task_status: str,
    *,
    blocked_reason: str | None,
    changed_by: uuid.UUID | None,
) -> None:
    try:
        status = TaskStatus(task_status)
    except ValueError as exc:
        raise ValueError("Unknown task status") from exc
    previous = details.task_status
    if status == TaskStatus.blocked:
        reason = (blocked_reason or "").strip()
        if not reason:
            raise ValueError("A blocked task needs a reason")
        details.blocked_reason = reason
    elif status != TaskStatus.blocked:
        details.blocked_reason = None
    if previous != status:
        _audit(
            db,
            child,
            "task_status",
            previous.value if hasattr(previous, "value") else previous,
            status.value,
            changed_by=changed_by,
            reason="task_status",
        )
        details.task_status = status
    if status == TaskStatus.done and child.status != UniversalStatus.completed:
        object_engine.change_status(db, child, UniversalStatus.completed, changed_by=changed_by)
        db.add(
            Activity(
                object_id=parent.id,
                user_id=changed_by,
                activity_type=ActivityType.task_completed,
                source_type_val=SourceType.manual,
                description=f"Completed task {child.code}",
            )
        )
        _audit(
            db, parent, "task_completed", None, child.code, changed_by=changed_by, reason="task_completed"
        )
    elif status == TaskStatus.cancelled and child.status != UniversalStatus.cancelled:
        object_engine.change_status(db, child, UniversalStatus.cancelled, changed_by=changed_by)


def promote_task_to_next_action(
    db: Session,
    parent: BusinessObject,
    task_id: uuid.UUID,
    *,
    changed_by: uuid.UUID | None,
) -> BusinessObject:
    child, _details = _child_task(db, parent, task_id)
    object_engine.update_load_bearing_field(
        db, parent, "next_action", child.title, changed_by=changed_by, reason="task_promoted"
    )
    return child


def confirm_commitments(
    db: Session,
    obj: BusinessObject,
    items: list[dict[str, Any]],
    *,
    changed_by: uuid.UUID | None,
) -> list[Commitment]:
    saved: list[Commitment] = []
    allowed = {p.value for p in CommitmentParty}
    for item in items:
        party_raw = str(item.get("party") or "").strip().lower()
        text = str(item.get("text") or "").strip()
        if not text or party_raw not in allowed:
            continue
        due = item.get("due_at")
        if isinstance(due, str):
            from app.services.enrichment_apply import parse_datetime

            due = parse_datetime(due)
        if isinstance(due, datetime) and due.tzinfo is None:
            due = due.replace(tzinfo=timezone.utc)
        row = Commitment(
            object_id=obj.id,
            party=CommitmentParty(party_raw),
            text=text,
            due_at=due if isinstance(due, datetime) else None,
            status="open",
        )
        db.add(row)
        db.flush()
        _audit(db, obj, "commitment", None, text, changed_by=changed_by, reason="commitment_confirmed")
        saved.append(row)
    return saved


def list_audit(
    db: Session,
    obj: BusinessObject,
    *,
    field: str | None = None,
) -> list[dict[str, Any]]:
    q = select(AuditLog).where(AuditLog.entity_id == obj.id).order_by(AuditLog.changed_at.desc())
    if field:
        q = q.where(AuditLog.field == field)
    rows = list(db.execute(q.limit(200)).scalars().all())
    user_ids = {r.changed_by for r in rows if r.changed_by}
    names: dict[uuid.UUID, str] = {}
    if user_ids:
        users = db.execute(select(AppUser).where(AppUser.id.in_(user_ids))).scalars().all()
        names = {u.id: u.full_name or u.email for u in users}
    out = []
    for row in rows:
        out.append(
            {
                "id": row.id,
                "entity": row.entity,
                "field": row.field,
                "old_value": row.old_value,
                "new_value": row.new_value,
                "changed_by": row.changed_by,
                "changed_by_name": names.get(row.changed_by) if row.changed_by else None,
                "reason": row.reason,
                "changed_at": row.changed_at,
            }
        )
    return out


def waiting_rows(db: Session, *, now: datetime | None = None) -> list[BusinessObject]:
    now = now or datetime.now(timezone.utc)
    return list(
        db.execute(
            select(BusinessObject)
            .where(
                BusinessObject.status.in_(
                    [UniversalStatus.waiting_internal, UniversalStatus.waiting_external]
                )
            )
            .order_by(BusinessObject.waiting_since.asc().nullslast(), BusinessObject.code.asc())
        ).scalars().all()
    )


def serialize_waiting(db: Session, rows: list[BusinessObject], *, now: datetime) -> list[dict[str, Any]]:
    if not rows:
        return []
    ids = [r.id for r in rows]
    last_rows = db.execute(
        select(Activity.object_id, func.max(Activity.occurred_at))
        .where(Activity.object_id.in_(ids))
        .group_by(Activity.object_id)
    ).all()
    last_map = {oid: at for oid, at in last_rows}
    owners = assignees_by_id(db, [r.owner_id for r in rows if r.owner_id])
    out = []
    for row in rows:
        anchor = row.waiting_since or last_map.get(row.id) or row.created_at
        days = 0
        if anchor is not None:
            if anchor.tzinfo is None:
                anchor = anchor.replace(tzinfo=timezone.utc)
            days = max(0, (now - anchor).days)
        owner = owners.get(row.owner_id) if row.owner_id else None
        status = row.status.value if hasattr(row.status, "value") else str(row.status)
        waiting_on = "internal"
        if status == "waiting_external":
            party = (row.customer_or_supplier or "").lower()
            otype = row.object_type.value if hasattr(row.object_type, "value") else str(row.object_type)
            waiting_on = "supplier" if party == "supplier" or otype == "supplier_quote" else "customer"
        out.append(
            {
                "id": row.id,
                "code": row.code,
                "title": row.title,
                "status": status,
                "object_type": row.object_type.value if hasattr(row.object_type, "value") else str(row.object_type),
                "owner_name": owner.label if owner else None,
                "days_waiting": days,
                "last_activity_at": last_map.get(row.id),
                "waiting_since": row.waiting_since,
                "waiting_on": waiting_on,
            }
        )
    return out


def promise_rows(db: Session, *, party: str) -> list[tuple[Commitment, BusinessObject]]:
    q = (
        select(Commitment, BusinessObject)
        .join(BusinessObject, BusinessObject.id == Commitment.object_id)
        .where(Commitment.status == "open")
        .order_by(Commitment.due_at.asc().nullslast(), BusinessObject.code.asc())
    )
    if party == "vps":
        q = q.where(Commitment.party == CommitmentParty.vps)
    else:
        q = q.where(Commitment.party.in_([CommitmentParty.customer, CommitmentParty.supplier]))
    return list(db.execute(q).all())
