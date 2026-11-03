"""Phase 2 thread actions: tasks, dated follow-ups, commitments, history (docs/13)."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.objects import _serialize
from app.core.db import get_db
from app.core.security import CurrentUser, get_current_user
from app.models.activity import Activity
from app.models.business_object import BusinessObject
from app.schemas.api import (
    BusinessObjectOut,
    CommitmentConfirmIn,
    FollowUpPromoteIn,
    FollowUpScheduleIn,
    TaskCreateIn,
    TaskPatchIn,
)
from app.services.classification_label import classification_categories_for, tags_for
from app.services.rbac import user_can_view_object

router = APIRouter(prefix="/api/objects", tags=["phase2"])


def _visible(db: Session, user: CurrentUser, object_id: UUID) -> BusinessObject:
    obj = db.get(BusinessObject, object_id)
    if not obj or not user_can_view_object(db, user, obj):
        raise HTTPException(404, "Not found")
    return obj


def _bad(exc: ValueError) -> HTTPException:
    return HTTPException(400, str(exc))


@router.post("/{object_id}/tasks")
def create_task(
    object_id: UUID,
    body: TaskCreateIn,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    from app.services.thread_phase2 import create_child_task

    parent = _visible(db, user, object_id)
    try:
        child = create_child_task(
            db,
            parent,
            title=body.title,
            due_at=body.due_at,
            assignee_id=body.assignee_id,
            changed_by=user.id,
        )
    except ValueError as exc:
        raise _bad(exc) from exc
    db.commit()
    return {"id": str(child.id), "code": child.code, "title": child.title}


@router.patch("/{object_id}/tasks/{task_id}")
def patch_task(
    object_id: UUID,
    task_id: UUID,
    body: TaskPatchIn,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    from app.services.thread_phase2 import update_child_task

    parent = _visible(db, user, object_id)
    try:
        child = update_child_task(
            db,
            parent,
            task_id,
            title=body.title,
            due_at=body.due_at,
            due_set=body.due_set,
            assignee_id=body.assignee_id,
            assignee_set=body.assignee_set,
            task_status=body.task_status,
            blocked_reason=body.blocked_reason,
            changed_by=user.id,
        )
    except ValueError as exc:
        raise _bad(exc) from exc
    db.commit()
    return {"id": str(child.id), "code": child.code, "status": child.status.value}


@router.post("/{object_id}/tasks/{task_id}/promote")
def promote_task(
    object_id: UUID,
    task_id: UUID,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    from app.services.thread_phase2 import promote_task_to_next_action

    parent = _visible(db, user, object_id)
    try:
        promote_task_to_next_action(db, parent, task_id, changed_by=user.id)
    except ValueError as exc:
        raise _bad(exc) from exc
    db.commit()
    db.refresh(parent)
    return {"next_action": parent.next_action}


@router.post("/{object_id}/follow-up/schedule", response_model=BusinessObjectOut)
def schedule_follow_up_endpoint(
    object_id: UUID,
    body: FollowUpScheduleIn,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    from app.services.thread_phase2 import schedule_follow_up

    obj = _visible(db, user, object_id)
    try:
        schedule_follow_up(
            db,
            obj,
            follow_up_at=body.follow_up_at,
            note=body.follow_up_note,
            owner_id=body.follow_up_owner_id or user.id,
            changed_by=user.id,
        )
    except ValueError as exc:
        raise _bad(exc) from exc
    db.commit()
    db.refresh(obj)
    tag_map = tags_for(db, [obj.id])
    return _serialize(
        obj,
        classification_categories_for(db, [obj.id]).get(obj.id),
        is_follow_up=True,
        tags=tag_map.get(obj.id, []),
    )


@router.post("/{object_id}/follow-up/promote")
def promote_follow_up_endpoint(
    object_id: UUID,
    body: FollowUpPromoteIn,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    from app.services.thread_phase2 import promote_follow_up

    obj = _visible(db, user, object_id)
    try:
        child = promote_follow_up(db, obj, mode=body.mode, changed_by=user.id)
    except ValueError as exc:
        raise _bad(exc) from exc
    db.commit()
    return {
        "mode": body.mode,
        "next_action": obj.next_action,
        "task_id": str(child.id) if child else None,
    }


@router.post("/{object_id}/commitments/extract")
def extract_object_commitments(
    object_id: UUID,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    """Suggest commitments. Nothing is stored until confirm."""
    from app.ai.service import get_ai_service
    from app.schemas.ai_contracts import ThreadContext

    obj = _visible(db, user, object_id)
    recent = list(
        db.execute(
            select(Activity)
            .where(Activity.object_id == obj.id)
            .order_by(Activity.occurred_at.desc())
            .limit(12)
        ).scalars().all()
    )
    recent.reverse()
    snippets = [
        (activity.original_text or activity.description or "").strip()[:400]
        for activity in recent
        if (activity.original_text or activity.description or "").strip()
    ]
    thread = ThreadContext(
        object_code=obj.code,
        title=obj.title,
        object_type=obj.object_type.value,
        status=obj.status.value,
        primary_category=obj.primary_category,
        ai_summary=obj.ai_summary,
        recent_activities=snippets,
        messages=[{"body": snippet} for snippet in snippets],
    )
    try:
        rows = get_ai_service().extract_commitments(thread)
    except Exception as exc:
        raise HTTPException(502, f"Commitment suggestion failed: {exc}") from exc
    return {
        "commitments": [
            {
                "party": row.party,
                "text": row.text,
                "due": row.due.isoformat() if hasattr(row.due, "isoformat") else row.due,
            }
            for row in rows
        ]
    }


@router.post("/{object_id}/commitments/confirm")
def confirm_object_commitments(
    object_id: UUID,
    body: CommitmentConfirmIn,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    from app.services.thread_phase2 import confirm_commitments

    obj = _visible(db, user, object_id)
    saved = confirm_commitments(
        db, obj, [item.model_dump() for item in body.items], changed_by=user.id
    )
    db.commit()
    return {
        "saved": [
            {
                "id": str(row.id),
                "party": row.party.value,
                "text": row.text,
                "due_at": row.due_at.isoformat() if row.due_at else None,
                "status": row.status,
            }
            for row in saved
        ]
    }


@router.get("/{object_id}/audit")
def object_audit(
    object_id: UUID,
    field: str | None = Query(None),
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    from app.services.thread_phase2 import list_audit

    obj = _visible(db, user, object_id)
    rows = list_audit(db, obj, field=field or None)
    return {
        "items": [
            {
                **row,
                "id": str(row["id"]),
                "changed_by": str(row["changed_by"]) if row["changed_by"] else None,
                "changed_at": row["changed_at"].isoformat() if row["changed_at"] else None,
            }
            for row in rows
        ]
    }
