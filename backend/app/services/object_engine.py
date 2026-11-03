from __future__ import annotations

import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.models.activity import Activity, AuditLog, ObjectCodeSequence
from app.models.business_object import BusinessObject
from app.models.details import (
    EngineeringDetails,
    EventDetails,
    FinanceAccountsDetails,
    InformationDetails,
    MeetingDetails,
    PurchaseDetails,
    PurchaseOrderDetails,
    RfqDetails,
    ServiceDetails,
    SupplierQuoteDetails,
    TaskDetails,
)
from app.models.enums import ActivityType, ObjectType, Priority, SourceType, UniversalStatus
from app.schemas.ai_contracts import CATEGORY_CODE_PREFIX

TYPE_PREFIX = {
    ObjectType.rfq: "RFQ",
    ObjectType.service_request: "SRV",
    ObjectType.supplier_quote: "SQ",
    ObjectType.meeting: "MTG",
    ObjectType.event: "EVT",
    ObjectType.information: "INF",
    ObjectType.task: "TSK",
    ObjectType.purchase_order: "PO",
    ObjectType.purchase: "PUR",
    ObjectType.finance_accounts: "FIN",
    ObjectType.engineering: "ENG",
}


def code_prefix_for(
    object_type: ObjectType, *, primary_category: str | None = None
) -> str:
    """Human-facing code prefix: category override (e.g. INV) else engine type."""
    cat = (primary_category or "").strip().upper().replace(" ", "_")
    if cat in CATEGORY_CODE_PREFIX:
        return CATEGORY_CODE_PREFIX[cat]
    return TYPE_PREFIX[object_type]

DETAILS_CLS = {
    ObjectType.rfq: RfqDetails,
    ObjectType.service_request: ServiceDetails,
    ObjectType.supplier_quote: SupplierQuoteDetails,
    ObjectType.meeting: MeetingDetails,
    ObjectType.event: EventDetails,
    ObjectType.information: InformationDetails,
    ObjectType.task: TaskDetails,
    ObjectType.purchase_order: PurchaseOrderDetails,
    ObjectType.purchase: PurchaseDetails,
    ObjectType.finance_accounts: FinanceAccountsDetails,
    ObjectType.engineering: EngineeringDetails,
}

LOAD_BEARING = {"owner_id", "status", "due_at", "priority", "organization_id", "estimated_value"}


def _jsonable(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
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


def _max_existing_code_n(db: Session, prefix: str, year: int) -> int:
    """Highest numeric suffix already used for PREFIX-YEAR-* (any object_type)."""
    like = f"{prefix}-{year}-%"
    # split_part: PO-2026-00008 → 00008
    n = db.execute(
        text(
            """
            SELECT COALESCE(
              MAX(CAST(NULLIF(split_part(code, '-', 3), '') AS INTEGER)),
              0
            )
            FROM business_object
            WHERE code LIKE :like
              AND code ~ :re
            """
        ),
        {"like": like, "re": f"^{prefix}-{year}-[0-9]+$"},
    ).scalar()
    return int(n or 0)


def next_object_code(
    db: Session,
    object_type: ObjectType,
    when: datetime | None = None,
    *,
    primary_category: str | None = None,
) -> str:
    """Allocate next human code for the emitted prefix (e.g. PO-2026-00009).

    Always keys the counter by ``prefix:{PREFIX}`` so AI creates (with category)
    and manual Needs-Review creates (type only) share one sequence. Syncs the
    counter forward from MAX(existing codes) so renames / dual keys cannot
    collide with ``business_object_code_key``.
    """
    when = when or datetime.now(timezone.utc)
    year = when.year
    prefix = code_prefix_for(object_type, primary_category=primary_category)
    seq_key = f"prefix:{prefix}"
    seq = db.execute(
        select(ObjectCodeSequence)
        .where(ObjectCodeSequence.object_type == seq_key, ObjectCodeSequence.year == year)
        .with_for_update()
    ).scalar_one_or_none()
    floor = _max_existing_code_n(db, prefix, year)
    if seq is None:
        seq = ObjectCodeSequence(object_type=seq_key, year=year, last_value=floor)
        db.add(seq)
        db.flush()
    elif seq.last_value < floor:
        seq.last_value = floor
    seq.last_value += 1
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
    primary_category: str | None = None,
    summary_family: str | None = None,
) -> BusinessObject:
    if not next_action or not str(next_action).strip():
        from app.services.acceptance import default_next_action_for

        next_action = default_next_action_for(object_type, primary_category=primary_category)
    code = next_object_code(db, object_type, primary_category=primary_category)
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
        primary_category=primary_category,
        summary_family=summary_family,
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
    try:
        from app.services.notifications import evaluate_critical_for_object

        evaluate_critical_for_object(db, obj)
    except Exception:
        pass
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
    if field == "status":
        _apply_waiting_since(db, obj, old, obj.status, changed_by=changed_by)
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
    # Assigning an owner takes the object out of triage/new → assigned.
    if (
        field == "owner_id"
        and new_value
        and obj.status in (UniversalStatus.new, UniversalStatus.triage)
    ):
        update_load_bearing_field(
            db,
            obj,
            "status",
            UniversalStatus.assigned,
            changed_by=changed_by,
            reason="owner_assigned",
        )
    # Immediate critical alerts (docs/02 §8) — quiet, deduped.
    if field in {"owner_id", "priority", "due_at", "status"}:
        try:
            from app.services.notifications import evaluate_critical_for_object

            evaluate_critical_for_object(db, obj)
        except Exception:
            pass
    return obj


_WAITING = {UniversalStatus.waiting_internal, UniversalStatus.waiting_external}


def _as_status(value: Any) -> UniversalStatus | None:
    if value is None:
        return None
    if isinstance(value, UniversalStatus):
        return value
    raw = value.value if hasattr(value, "value") else value
    return UniversalStatus(str(raw))


def _apply_waiting_since(
    db: Session,
    obj: BusinessObject,
    old: Any,
    new: Any,
    *,
    changed_by: uuid.UUID | None,
) -> None:
    """Start the wait clock on entry; clear it on exit. A switch of wait direction restarts it."""
    old_status = _as_status(old)
    new_status = _as_status(new)
    if old_status == new_status:
        return
    if new_status in _WAITING:
        previous = obj.waiting_since
        started = datetime.now(timezone.utc)
        obj.waiting_since = started
        write_audit(
            db,
            entity="business_object",
            entity_id=obj.id,
            field="waiting_since",
            old=previous,
            new=started,
            changed_by=changed_by,
            reason="entered_waiting",
        )
        return
    if obj.waiting_since is not None:
        previous = obj.waiting_since
        obj.waiting_since = None
        write_audit(
            db,
            entity="business_object",
            entity_id=obj.id,
            field="waiting_since",
            old=previous,
            new=None,
            changed_by=changed_by,
            reason="left_waiting",
        )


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
