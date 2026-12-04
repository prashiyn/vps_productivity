from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.security import CurrentUser, get_current_user
from app.models.activity import Notification
from app.schemas.api import MarkNotificationsReadIn, NotificationOut
from app.services.notifications import CRITICAL_KINDS

router = APIRouter(prefix="/api", tags=["notifications"])


@router.get("/notifications", response_model=list[NotificationOut])
def list_notifications(
    unread_only: bool = False,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    if user.id is None:
        return []
    q = (
        select(Notification)
        .where(Notification.user_id == user.id)
        .order_by(Notification.created_at.desc())
        .limit(50)
    )
    if unread_only:
        q = q.where(Notification.is_read.is_(False))
    rows = db.execute(q).scalars().all()
    return [
        NotificationOut(
            id=n.id,
            kind=n.kind,
            title=n.title,
            body=n.body,
            object_id=n.object_id,
            is_read=n.is_read,
            created_at=n.created_at,
        )
        for n in rows
    ]


@router.get("/notifications/unread-count")
def unread_count(
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    if user.id is None:
        return {"unread": 0, "critical_unread": 0}
    unread = int(
        db.execute(
            select(func.count())
            .select_from(Notification)
            .where(Notification.user_id == user.id, Notification.is_read.is_(False))
        ).scalar()
        or 0
    )
    critical_unread = int(
        db.execute(
            select(func.count())
            .select_from(Notification)
            .where(
                Notification.user_id == user.id,
                Notification.is_read.is_(False),
                Notification.kind.in_(sorted(CRITICAL_KINDS)),
            )
        ).scalar()
        or 0
    )
    return {"unread": unread, "critical_unread": critical_unread}


@router.post("/notifications/mark-read")
def mark_read(
    body: MarkNotificationsReadIn,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    if user.id is None:
        return {"ok": True, "updated": 0}
    updated = 0
    for nid in body.ids:
        n = db.get(Notification, nid)
        if n and n.user_id == user.id and not n.is_read:
            n.is_read = True
            updated += 1
    db.commit()
    return {"ok": True, "updated": updated}


@router.post("/notifications/mark-all-read")
def mark_all_read(
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    if user.id is None:
        return {"ok": True, "updated": 0}
    rows = (
        db.execute(
            select(Notification).where(
                Notification.user_id == user.id,
                Notification.is_read.is_(False),
            )
        )
        .scalars()
        .all()
    )
    for n in rows:
        n.is_read = True
    db.commit()
    return {"ok": True, "updated": len(rows)}
