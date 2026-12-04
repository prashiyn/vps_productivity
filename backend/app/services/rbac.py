"""Object visibility / RBAC (docs/roles.md)."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import Select, func, or_, select
from sqlalchemy.orm import Session

from app.core.security import CurrentUser, UserRole
from app.models.assignee import Assignee
from app.models.business_object import BusinessObject
from app.models.details import TaskDetails

# Members may PATCH these on business_object (due_at only via enrichment).
MEMBER_PATCH_FIELDS = frozenset({"next_action", "estimated_value", "owner_id"})

# Enrichment field_updates members may confirm.
MEMBER_ENRICHMENT_FIELDS = frozenset(
    {
        "next_action",
        "due_at",
        "deadline",
        "title",
        "description",
        "technical_requirements",
        "quotation_deadline",
        "estimated_value",
        "follow_up_at",
        "follow_up_date",
        "follow_up",
        "follow_up_note",
    }
)

MEMBER_FORBIDDEN_ENRICHMENT = frozenset({"owner_id", "status", "priority", "organization_id"})


def is_manager(user: CurrentUser) -> bool:
    return user.role in (UserRole.admin, UserRole.manager)


def assignee_ids_for_email(db: Session, email: str | None) -> list[UUID]:
    if not email:
        return []
    return list(
        db.execute(
            select(Assignee.id).where(
                func.lower(Assignee.email) == email.lower(),
                Assignee.is_active.is_(True),
            )
        )
        .scalars()
        .all()
    )


def task_object_ids_for_user(db: Session, user_id: UUID | None) -> list[UUID]:
    if user_id is None:
        return []
    return list(
        db.execute(
            select(TaskDetails.object_id).where(TaskDetails.assignee_id == user_id)
        )
        .scalars()
        .all()
    )


def parent_ids_for_assigned_tasks(db: Session, user_id: UUID | None) -> list[UUID]:
    if user_id is None:
        return []
    return list(
        db.execute(
            select(TaskDetails.parent_object_id).where(
                TaskDetails.assignee_id == user_id,
                TaskDetails.parent_object_id.is_not(None),
            )
        )
        .scalars()
        .all()
    )


def member_visibility_clause(db: Session, user: CurrentUser):
    """SQLAlchemy boolean clause: objects a member may see."""
    parts = []
    if user.id is not None:
        parts.append(BusinessObject.next_action_owner_id == user.id)
        task_ids = task_object_ids_for_user(db, user.id)
        if task_ids:
            parts.append(BusinessObject.id.in_(task_ids))
        parent_ids = parent_ids_for_assigned_tasks(db, user.id)
        if parent_ids:
            parts.append(BusinessObject.id.in_(parent_ids))
    assignee_ids = assignee_ids_for_email(db, user.email)
    if assignee_ids:
        parts.append(BusinessObject.owner_id.in_(assignee_ids))
    if not parts:
        return False
    return or_(*parts)


def apply_visibility_filter(stmt: Select, user: CurrentUser, db: Session | None = None) -> Select:
    """List visibility for business_object queries."""
    if user.id is None and not user.email:
        return stmt.where(False)
    if is_manager(user):
        return stmt
    if db is None:
        # Callers that omit db: deny rather than open the floodgates.
        return stmt.where(False)
    return stmt.where(member_visibility_clause(db, user))


def visibility_scope(user: CurrentUser) -> dict[str, Any]:
    if user.id is None and not user.email:
        return {"scope": "none"}
    if is_manager(user):
        return {"scope": "all"}
    return {"scope": "member_assigned", "user_id": str(user.id) if user.id else None, "email": user.email}


def user_can_view_object(db: Session, user: CurrentUser, obj: BusinessObject) -> bool:
    if user.id is None and not user.email:
        return False
    if is_manager(user):
        return True
    if user.id is not None and obj.next_action_owner_id == user.id:
        return True
    if obj.owner_id:
        assignee_ids = set(assignee_ids_for_email(db, user.email))
        if obj.owner_id in assignee_ids:
            return True
    if user.id is not None:
        td = db.get(TaskDetails, obj.id)
        if td and td.assignee_id == user.id:
            return True
        # Parent of a task assigned to me
        parent_hit = db.execute(
            select(TaskDetails.object_id).where(
                TaskDetails.parent_object_id == obj.id,
                TaskDetails.assignee_id == user.id,
            ).limit(1)
        ).scalar_one_or_none()
        if parent_hit:
            return True
    return False


def assert_member_patch_allowed(user: CurrentUser, fields: set[str]) -> None:
    """Raise 403 if a member tries to patch forbidden business_object fields."""
    if is_manager(user):
        return
    blocked = fields - MEMBER_PATCH_FIELDS
    if blocked:
        raise HTTPException(
            status_code=403,
            detail=f"Members cannot change: {', '.join(sorted(blocked))}",
        )


def filter_member_enrichment_fields(
    field_updates: list[dict[str, Any]],
    *,
    role: UserRole,
) -> list[dict[str, Any]]:
    if role in (UserRole.admin, UserRole.manager):
        return field_updates
    out = []
    for fu in field_updates:
        field = (fu.get("field") or "").strip()
        if field in MEMBER_ENRICHMENT_FIELDS:
            out.append(fu)
    return out


def validate_member_due_enrichment(
    field_updates: list[dict[str, Any]],
    *,
    current_next_action: str | None,
    role: UserRole,
) -> None:
    """Q9: due change via enrichment requires next_action in the same confirm."""
    if role in (UserRole.admin, UserRole.manager):
        return
    fields = {(fu.get("field") or "").strip() for fu in field_updates}
    due_fields = fields & {"due_at", "deadline", "quotation_deadline"}
    if not due_fields:
        return
    if "next_action" not in fields:
        raise HTTPException(
            status_code=400,
            detail="Changing due date requires confirming next_action in the same enrichment",
        )
    next_val = None
    for fu in field_updates:
        if (fu.get("field") or "").strip() == "next_action":
            next_val = fu.get("value")
            break
    text = (str(next_val).strip() if next_val is not None else "") or (current_next_action or "").strip()
    if not text:
        raise HTTPException(
            status_code=400,
            detail="Changing due date requires a non-empty next_action",
        )
