"""Daily digests + critical alerts — Slice 10."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select

from app.core.db import SessionLocal
from app.models.activity import Notification
from app.models.business_object import BusinessObject
from app.models.enums import ObjectType, Priority, UniversalStatus, UserRole
from app.models.identity import AppUser
from workers.celery_app import celery_app


def _count(db, *clauses) -> int:
    q = select(func.count()).select_from(BusinessObject)
    for c in clauses:
        q = q.where(c)
    return int(db.execute(q).scalar() or 0)


@celery_app.task(name="workers.tasks.digest_notify.digest_notify")
def digest_notify() -> dict:
    db = SessionLocal()
    created = 0
    try:
        now = datetime.now(timezone.utc)
        start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        users = db.execute(select(AppUser).where(AppUser.is_active.is_(True))).scalars().all()
        for user in users:
            overdue = _count(
                db,
                BusinessObject.owner_id == user.id,
                BusinessObject.due_at < now,
                BusinessObject.status.notin_([UniversalStatus.completed, UniversalStatus.cancelled]),
            )
            due_today = _count(
                db,
                BusinessObject.owner_id == user.id,
                BusinessObject.due_at >= start,
                BusinessObject.due_at < start + timedelta(days=1),
            )
            new_rfqs = _count(
                db,
                BusinessObject.owner_id == user.id,
                BusinessObject.object_type == ObjectType.rfq,
                BusinessObject.status.in_([UniversalStatus.new, UniversalStatus.triage, UniversalStatus.assigned]),
            )
            waiting = _count(
                db,
                BusinessObject.owner_id == user.id,
                BusinessObject.status == UniversalStatus.waiting_external,
            )
            body = (
                f"{overdue} overdue · {due_today} due today · "
                f"{new_rfqs} RFQs needing attention · {waiting} waiting on customers"
            )
            db.add(
                Notification(
                    user_id=user.id,
                    kind="digest",
                    title="Daily work digest",
                    body=body,
                )
            )
            created += 1

            if user.role in (UserRole.manager, UserRole.admin):
                unowned = _count(
                    db,
                    BusinessObject.owner_id.is_(None),
                    BusinessObject.status.notin_([UniversalStatus.completed, UniversalStatus.cancelled]),
                )
                pipeline = db.execute(
                    select(func.coalesce(func.sum(BusinessObject.estimated_value), 0)).where(
                        BusinessObject.object_type == ObjectType.rfq,
                        BusinessObject.status.notin_(
                            [UniversalStatus.completed, UniversalStatus.cancelled]
                        ),
                    )
                ).scalar() or 0
                db.add(
                    Notification(
                        user_id=user.id,
                        kind="digest",
                        title="Management digest",
                        body=(
                            f"Unowned {unowned} · overdue {_count(db, BusinessObject.due_at < now, BusinessObject.status.notin_([UniversalStatus.completed, UniversalStatus.cancelled]))} · "
                            f"pipeline ₹{pipeline}"
                        ),
                    )
                )
                created += 1

        # Critical alerts (exceptions only)
        critical_unowned = db.execute(
            select(BusinessObject).where(
                BusinessObject.owner_id.is_(None),
                BusinessObject.priority == Priority.critical,
                BusinessObject.status.notin_([UniversalStatus.completed, UniversalStatus.cancelled]),
            )
        ).scalars().all()
        managers = [u for u in users if u.role in (UserRole.manager, UserRole.admin)]
        for obj in critical_unowned:
            for m in managers:
                db.add(
                    Notification(
                        user_id=m.id,
                        kind="critical",
                        title=f"Unassigned critical: {obj.code}",
                        body=obj.title,
                        object_id=obj.id,
                    )
                )
                created += 1

        high_overdue_rfq = db.execute(
            select(BusinessObject).where(
                BusinessObject.object_type == ObjectType.rfq,
                BusinessObject.due_at < now,
                BusinessObject.priority.in_([Priority.high, Priority.critical]),
                BusinessObject.status.notin_([UniversalStatus.completed, UniversalStatus.cancelled]),
            )
        ).scalars().all()
        for obj in high_overdue_rfq:
            for m in managers:
                db.add(
                    Notification(
                        user_id=m.id,
                        kind="critical",
                        title=f"Overdue high-value RFQ: {obj.code}",
                        body=obj.title,
                        object_id=obj.id,
                    )
                )
                created += 1

        db.commit()
        return {"status": "ok", "notifications_created": created}
    except Exception as exc:
        db.rollback()
        return {"status": "error", "error": str(exc)}
    finally:
        db.close()
