from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.activity import Activity, AuditLog, ObjectCodeSequence
from app.models.business_object import BusinessObject
from app.models.details import (
    EventDetails,
    InformationDetails,
    MeetingDetails,
    RfqDetails,
    ServiceDetails,
    SupplierQuoteDetails,
    TaskDetails,
)
from app.models.enums import ActivityType, ObjectType, Priority, SourceType, UniversalStatus

TYPE_PREFIX = {
    ObjectType.rfq: "RFQ",
    ObjectType.service_request: "SRV",
    ObjectType.supplier_quote: "SQ",
    ObjectType.meeting: "MTG",
    ObjectType.event: "EVT",
    ObjectType.information: "INF",
    ObjectType.task: "TSK",
}

DETAILS_CLS = {
    ObjectType.rfq: RfqDetails,
    ObjectType.service_request: ServiceDetails,
    ObjectType.supplier_quote: SupplierQuoteDetails,
    ObjectType.meeting: MeetingDetails,
    ObjectType.event: EventDetails,
    ObjectType.information: InformationDetails,
    ObjectType.task: TaskDetails,
}

LOAD_BEARING = {"owner_id", "status", "due_at", "priority", "organization_id", "estimated_value"}


def _jsonable(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    if hasattr(value, "value"):
        return value.value
    return value


def write_audit(
    db: Session,
    *,
    entity: str,
    entity_id: uuid.UUID,
    field: str,
    old: Any,
    new: Any,
    changed_by: uuid.UUID | None = None,
    reason: str | None = None,
) -> AuditLog:
    row = AuditLog(
        entity=entity,
        entity_id=entity_id,
        field=field,
        old_value={"value": _jsonable(old)},
        new_value={"value": _jsonable(new)},
        changed_by=changed_by,
        reason=reason,
    )
    db.add(row)
    return row


def next_object_code(db: Session, object_type: ObjectType, when: datetime | None = None) -> str:
    when = when or datetime.now(timezone.utc)
    year = when.year
    seq = db.execute(
        select(ObjectCodeSequence)
        .where(ObjectCodeSequence.object_type == object_type.value, ObjectCodeSequence.year == year)
        .with_for_update()
    ).scalar_one_or_none()
    if seq is None:
        seq = ObjectCodeSequence(object_type=object_type.value, year=year, last_value=0)
        db.add(seq)
        db.flush()
    seq.last_value += 1
    prefix = TYPE_PREFIX[object_type]
    return f"{prefix}-{year}-{seq.last_value:05d}"


def create_business_object(
    db: Session,
    *,
    object_type: ObjectType,
    title: str,
    description: str | None = None,
    owner_id: uuid.UUID | None = None,
    organization_id: uuid.UUID | None = None,
    priority: Priority = Priority.medium,
    status: UniversalStatus = UniversalStatus.new,
    next_action: str | None = None,
    due_at: datetime | None = None,
    source_type: SourceType = SourceType.manual,
    source_ref: str | None = None,
    details: dict[str, Any] | None = None,
    created_by: uuid.UUID | None = None,
    ai_confidence: float | None = None,
    ai_summary: str | None = None,
) -> BusinessObject:
    code = next_object_code(db, object_type)
    obj = BusinessObject(
        code=code,
        object_type=object_type,
        title=title,
        description=description,
        owner_id=owner_id,
        organization_id=organization_id,
        priority=priority,
        status=status,
        next_action=next_action,
        due_at=due_at,
        source_type_val=source_type,
        source_ref=source_ref,
        ai_confidence=ai_confidence,
        ai_summary=ai_summary,
    )
    db.add(obj)
    db.flush()

    details_cls = DETAILS_CLS[object_type]
    detail_row = details_cls(object_id=obj.id)
    for k, v in (details or {}).items():
        if hasattr(detail_row, k):
            setattr(detail_row, k, v)
    db.add(detail_row)

    write_audit(
        db,
        entity="business_object",
        entity_id=obj.id,
        field="created",
        old=None,
        new=code,
        changed_by=created_by,
        reason="object_created",
    )
    return obj


def update_load_bearing_field(
    db: Session,
    obj: BusinessObject,
    field: str,
    new_value: Any,
    *,
    changed_by: uuid.UUID | None = None,
    reason: str | None = None,
) -> BusinessObject:
    if field not in LOAD_BEARING and field not in {"next_action", "next_action_owner_id", "title", "description"}:
        raise ValueError(f"Unsupported field: {field}")
    old = getattr(obj, field)
    if field == "status" and isinstance(new_value, str):
        new_value = UniversalStatus(new_value)
    if field == "priority" and isinstance(new_value, str):
        new_value = Priority(new_value)
    setattr(obj, field, new_value)
    write_audit(
        db,
        entity="business_object",
        entity_id=obj.id,
        field=field,
        old=old,
        new=new_value,
        changed_by=changed_by,
        reason=reason,
    )
    activity_map = {
        "owner_id": ActivityType.owner_change,
        "status": ActivityType.status_change,
        "priority": ActivityType.priority_change,
        "due_at": ActivityType.due_change,
    }
    if field in activity_map:
        db.add(
            Activity(
                object_id=obj.id,
                user_id=changed_by,
                activity_type=activity_map[field],
                source_type_val=SourceType.system,
                description=f"{field} changed",
                changes={"field": field, "old": _jsonable(old), "new": _jsonable(new_value)},
            )
        )
    if field == "status" and new_value == UniversalStatus.completed:
        obj.completed_at = datetime.now(timezone.utc)
    return obj


def change_owner(
    db: Session, obj: BusinessObject, owner_id: uuid.UUID | None, *, changed_by: uuid.UUID | None = None
) -> BusinessObject:
    return update_load_bearing_field(db, obj, "owner_id", owner_id, changed_by=changed_by, reason="owner_change")


def change_status(
    db: Session, obj: BusinessObject, status: UniversalStatus | str, *, changed_by: uuid.UUID | None = None
) -> BusinessObject:
    return update_load_bearing_field(db, obj, "status", status, changed_by=changed_by, reason="status_change")


def change_due(
    db: Session, obj: BusinessObject, due_at: datetime | None, *, changed_by: uuid.UUID | None = None
) -> BusinessObject:
    return update_load_bearing_field(db, obj, "due_at", due_at, changed_by=changed_by, reason="due_change")


def change_priority(
    db: Session, obj: BusinessObject, priority: Priority | str, *, changed_by: uuid.UUID | None = None
) -> BusinessObject:
    return update_load_bearing_field(db, obj, "priority", priority, changed_by=changed_by, reason="priority_change")
