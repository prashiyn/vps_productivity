"""Apply confirmed enrichment proposals (audited). Used by the Thread API."""

from __future__ import annotations

import logging
from datetime import date, datetime, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.activity import Activity, Commitment
from app.models.assignee import Assignee
from app.models.business_object import BusinessObject
from app.models.enums import (
    ActivityType,
    CommitmentParty,
    ObjectType,
    Priority,
    SourceType,
    TaskStatus,
    UniversalStatus,
)
from app.schemas.ai_contracts import ThreadContext
from app.services import object_engine

logger = logging.getLogger(__name__)

LOAD_BEARING_ALIASES = {
    "due_at": "due_at",
    "deadline": "due_at",
    "priority": "priority",
    "owner_id": "owner_id",
    "status": "status",
    "organization_id": "organization_id",
    "estimated_value": "estimated_value",
}

# AI often invents labels outside the universal ladder — map common synonyms.
_STATUS_ALIASES: dict[str, UniversalStatus] = {
    "on_hold": UniversalStatus.waiting_internal,
    "hold": UniversalStatus.waiting_internal,
    "paused": UniversalStatus.waiting_internal,
    "parked": UniversalStatus.waiting_internal,
    "blocked": UniversalStatus.waiting_internal,
    "waiting": UniversalStatus.waiting_external,
    "waiting_customer": UniversalStatus.waiting_external,
    "waiting_on_customer": UniversalStatus.waiting_external,
    "customer_waiting": UniversalStatus.waiting_external,
    "waiting_supplier": UniversalStatus.waiting_external,
    "waiting_on_supplier": UniversalStatus.waiting_external,
    "waiting_vps": UniversalStatus.waiting_internal,
    "waiting_on_vps": UniversalStatus.waiting_internal,
    "waiting_internal": UniversalStatus.waiting_internal,
    "waiting_external": UniversalStatus.waiting_external,
    "active": UniversalStatus.in_progress,
    "working": UniversalStatus.in_progress,
    "open": UniversalStatus.assigned,
    "review": UniversalStatus.ready_for_review,
    "ready": UniversalStatus.ready_for_review,
    "done": UniversalStatus.completed,
    "complete": UniversalStatus.completed,
    "closed": UniversalStatus.completed,
    "canceled": UniversalStatus.cancelled,
    "cancelled": UniversalStatus.cancelled,
}

_PRIORITY_ALIASES: dict[str, Priority] = {
    "urgent": Priority.critical,
    "normal": Priority.medium,
    "med": Priority.medium,
    "mid": Priority.medium,
}


def _norm_label(value: Any) -> str:
    return str(value or "").strip().lower().replace(" ", "_").replace("-", "_")


def coerce_universal_status(value: Any) -> UniversalStatus | None:
    """Map AI / free-text status to UniversalStatus, or None if unusable."""
    if isinstance(value, UniversalStatus):
        return value
    raw = _norm_label(value)
    if not raw:
        return None
    try:
        return UniversalStatus(raw)
    except ValueError:
        return _STATUS_ALIASES.get(raw)


def coerce_priority(value: Any) -> Priority | None:
    if isinstance(value, Priority):
        return value
    raw = _norm_label(value)
    if not raw:
        return None
    try:
        return Priority(raw)
    except ValueError:
        return _PRIORITY_ALIASES.get(raw)


def parse_datetime(value: Any) -> datetime | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, date) and not isinstance(value, datetime):
        return datetime(value.year, value.month, value.day, tzinfo=timezone.utc)
    text = str(value).strip()
    if not text:
        return None
    if len(text) == 10:
        d = date.fromisoformat(text)
        return datetime(d.year, d.month, d.day, tzinfo=timezone.utc)
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def assignee_id_for_email(db: Session, email: str | None) -> UUID | None:
    if not email:
        return None
    return db.execute(
        select(Assignee.id).where(
            func.lower(Assignee.email) == email.lower(),
            Assignee.is_active.is_(True),
        )
    ).scalar_one_or_none()


def apply_field_update(
    db: Session,
    obj: BusinessObject,
    field: str,
    value: Any,
    *,
    changed_by: UUID | None,
) -> bool:
    """Apply one proposed field update. Returns True if something was written.

    Invalid enum values (e.g. AI inventing ``on_hold``) are coerced or skipped —
    never raised — so workbook / Thread confirm can still apply other fields.
    """
    if field in LOAD_BEARING_ALIASES:
        target = LOAD_BEARING_ALIASES[field]
        if target == "due_at":
            value = parse_datetime(value)
            if value is None:
                return False
        elif target == "status":
            coerced = coerce_universal_status(value)
            if coerced is None:
                # Preserve free-text as type overlay instead of aborting apply.
                label = str(value).strip()[:64] if value is not None else ""
                if not label:
                    return False
                old = obj.type_status
                if old == label:
                    return False
                obj.type_status = label
                object_engine.write_audit(
                    db,
                    entity="business_object",
                    entity_id=obj.id,
                    field="type_status",
                    old=old,
                    new=label,
                    changed_by=changed_by,
                    reason="enrichment_confirm",
                )
                logger.info(
                    "enrichment status %r not in UniversalStatus for %s; stored as type_status",
                    value,
                    obj.code,
                )
                return True
            value = coerced
        elif target == "priority":
            coerced = coerce_priority(value)
            if coerced is None:
                logger.warning(
                    "skipping invalid enrichment priority %r for %s", value, obj.code
                )
                return False
            value = coerced
        object_engine.update_load_bearing_field(
            db, obj, target, value, changed_by=changed_by, reason="enrichment_confirm"
        )
        return True
    if field in {"next_action", "title", "description"}:
        object_engine.update_load_bearing_field(
            db, obj, field, value, changed_by=changed_by, reason="enrichment_confirm"
        )
        return True
    if field == "type_status":
        label = str(value).strip()[:64] if value is not None else ""
        if not label:
            return False
        old = obj.type_status
        if old == label:
            return False
        obj.type_status = label
        object_engine.write_audit(
            db,
            entity="business_object",
            entity_id=obj.id,
            field="type_status",
            old=old,
            new=label,
            changed_by=changed_by,
            reason="enrichment_confirm",
        )
        return True
    if field == "technical_requirements" and obj.object_type == ObjectType.rfq:
        from app.models.details import RfqDetails

        details = db.get(RfqDetails, obj.id)
        if not details:
            return False
        existing = details.technical_requirements or ""
        details.technical_requirements = (existing + "\n" + str(value)).strip()
        object_engine.write_audit(
            db,
            entity="rfq_details",
            entity_id=obj.id,
            field="technical_requirements",
            old=existing,
            new=details.technical_requirements,
            changed_by=changed_by,
            reason="enrichment_confirm",
        )
        return True
    if field == "quotation_deadline" and obj.object_type == ObjectType.rfq:
        from app.models.details import RfqDetails

        details = db.get(RfqDetails, obj.id)
        parsed = parse_datetime(value)
        if not details or not parsed:
            return False
        old = details.quotation_deadline
        details.quotation_deadline = parsed
        object_engine.write_audit(
            db,
            entity="rfq_details",
            entity_id=obj.id,
            field="quotation_deadline",
            old=old,
            new=parsed,
            changed_by=changed_by,
            reason="enrichment_confirm",
        )
        object_engine.change_due(db, obj, parsed, changed_by=changed_by)
        return True
    return False


def refresh_ai_summary(db: Session, obj: BusinessObject, *, note_summary: str | None = None) -> str | None:
    """Re-summarise the thread after enrichment confirm (docs/02 §5 step 5)."""
    recent = list(
        db.execute(
            select(Activity)
            .where(Activity.object_id == obj.id)
            .order_by(Activity.occurred_at.desc())
            .limit(12)
        ).scalars().all()
    )
    recent.reverse()
    snippets = []
    for a in recent:
        bit = (a.original_text or a.description or "").strip()
        if bit:
            snippets.append(bit[:400])
    thread = ThreadContext(
        object_code=obj.code,
        title=obj.title,
        object_type=obj.object_type.value if hasattr(obj.object_type, "value") else str(obj.object_type),
        status=obj.status.value if hasattr(obj.status, "value") else str(obj.status),
        primary_category=obj.primary_category,
        ai_summary=obj.ai_summary,
        recent_activities=snippets,
        messages=[{"body": s} for s in snippets],
        object_fields={
            "next_action": obj.next_action,
            "due_at": obj.due_at.isoformat() if obj.due_at else None,
            "priority": obj.priority.value if hasattr(obj.priority, "value") else str(obj.priority),
        },
    )
    try:
        from app.ai.service import get_ai_service

        result = get_ai_service().summarize(thread)
        text = getattr(result, "summary", None) or str(result)
    except Exception as exc:
        logger.warning("enrichment summarize failed for %s: %s", obj.code, exc)
        text = None
    if not text and note_summary:
        prior = (obj.ai_summary or "").strip()
        text = f"{prior}\n\nUpdate: {note_summary}".strip() if prior else note_summary
    if text:
        old = obj.ai_summary
        obj.ai_summary = text[:4000]
        object_engine.write_audit(
            db,
            entity="business_object",
            entity_id=obj.id,
            field="ai_summary",
            old=old,
            new=obj.ai_summary,
            changed_by=None,
            reason="enrichment_summary_refresh",
        )
    return obj.ai_summary


_FOLLOW_UP_FIELDS = frozenset(
    {"follow_up_at", "follow_up_date", "follow_up", "follow_up_note"}
)


def _is_follow_up_task_title(title: str) -> bool:
    lower = title.lower()
    return "follow up" in lower or "follow-up" in lower or "followup" in lower


def extract_follow_up_schedule(
    data: dict[str, Any],
    *,
    selected_fields: list[str] | None = None,
) -> tuple[datetime | None, str | None]:
    """Pull a dated follow-up from field_updates and/or follow-up-like suggested tasks."""
    when: datetime | None = None
    note: str | None = None
    allow = set(selected_fields) if selected_fields is not None else None

    for fu in data.get("field_updates") or []:
        field = (fu.get("field") or "").strip()
        if not field:
            continue
        if allow is not None and field not in allow:
            continue
        key = field.lower()
        if key in {"follow_up_at", "follow_up_date", "follow_up"}:
            parsed = parse_datetime(fu.get("value"))
            if parsed is not None:
                when = parsed
        elif key == "follow_up_note":
            text = str(fu.get("value") or "").strip()
            if text:
                note = text

    if when is None:
        for task in data.get("suggested_tasks") or []:
            title = (task.get("title") or "").strip()
            if not title or not _is_follow_up_task_title(title):
                continue
            parsed = parse_datetime(task.get("due"))
            if parsed is None:
                continue
            when = parsed
            note = note or title
            break

    if when is not None and not note:
        note = (data.get("summary") or "").strip() or "Follow up"
    return when, note


def apply_enrichment_confirm(
    db: Session,
    obj: BusinessObject,
    activity: Activity,
    *,
    user_id: UUID | None,
    user_email: str | None,
    apply_field_updates: bool = True,
    apply_tasks: bool = True,
    apply_commitments: bool = True,
    apply_follow_up: bool = True,
    selected_fields: list[str] | None = None,
    task_assignees: dict[str, UUID] | None = None,
    refresh_summary: bool = True,
) -> dict[str, Any]:
    """Apply a stored enrichment proposal. Raises ValueError if already confirmed."""
    existing = activity.changes or {}
    if existing.get("confirmed"):
        raise ValueError("enrichment already confirmed")

    data = activity.ai_interpretation or {}
    applied: dict[str, Any] = {
        "confirmed": True,
        "field_updates": [],
        "tasks": [],
        "commitments": [],
        "follow_up": None,
        "summary_refreshed": False,
    }

    if apply_field_updates:
        for fu in data.get("field_updates") or []:
            field = fu.get("field")
            if not field:
                continue
            if selected_fields is not None and field not in selected_fields:
                continue
            # Dated follow-up is applied via schedule_follow_up below.
            if field.lower() in _FOLLOW_UP_FIELDS:
                continue
            try:
                if apply_field_update(db, obj, field, fu.get("value"), changed_by=user_id):
                    applied["field_updates"].append(field)
            except Exception as exc:
                logger.warning(
                    "enrichment field_update skipped for %s field=%s: %s",
                    obj.code,
                    field,
                    exc,
                )

    if apply_tasks:
        default_owner = assignee_id_for_email(db, user_email)
        for task in data.get("suggested_tasks") or []:
            title = (task.get("title") or "").strip()
            if not title:
                continue
            due = parse_datetime(task.get("due"))
            owner = (task_assignees or {}).get(title) or default_owner
            child = object_engine.create_business_object(
                db,
                object_type=ObjectType.task,
                title=title,
                owner_id=owner,
                due_at=due,
                source_type=SourceType.manual,
                details={
                    "parent_object_id": obj.id,
                    "assignee_id": user_id,
                    "task_status": TaskStatus.open,
                },
                created_by=user_id,
            )
            db.add(
                Activity(
                    object_id=obj.id,
                    user_id=user_id,
                    activity_type=ActivityType.task_created,
                    description=f"Created task {child.code}: {title}",
                )
            )
            applied["tasks"].append({"code": child.code, "title": title, "id": str(child.id)})

    if apply_commitments:
        for c in data.get("commitments") or []:
            party_raw = (c.get("party") or "").strip().lower()
            text = (c.get("text") or "").strip()
            if not text or party_raw not in {p.value for p in CommitmentParty}:
                continue
            due = parse_datetime(c.get("due"))
            db.add(
                Commitment(
                    object_id=obj.id,
                    party=CommitmentParty(party_raw),
                    text=text,
                    due_at=due,
                    source_activity_id=activity.id,
                )
            )
            applied["commitments"].append(text)

    # Schedule when the user is applying fields and/or tasks (same Confirm click).
    if apply_follow_up and (apply_field_updates or apply_tasks):
        when, note = extract_follow_up_schedule(data, selected_fields=selected_fields)
        if when is not None:
            from app.services.thread_phase2 import schedule_follow_up

            try:
                schedule_follow_up(
                    db,
                    obj,
                    follow_up_at=when,
                    note=note,
                    owner_id=user_id,
                    changed_by=user_id,
                )
                applied["follow_up"] = {
                    "follow_up_at": when.isoformat(),
                    "follow_up_note": note,
                }
                for key in ("follow_up_at", "follow_up_note"):
                    if key not in applied["field_updates"]:
                        applied["field_updates"].append(key)
            except Exception as exc:
                logger.warning(
                    "enrichment follow-up schedule skipped for %s: %s", obj.code, exc
                )

    if refresh_summary:
        note_summary = data.get("summary") if isinstance(data, dict) else None
        refreshed = refresh_ai_summary(db, obj, note_summary=note_summary)
        applied["summary_refreshed"] = bool(refreshed)

    activity.changes = applied
    return applied
