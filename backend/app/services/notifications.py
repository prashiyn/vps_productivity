"""Quiet notifications: digests + critical-only alerts (docs/02 §8)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from app.models.activity import Notification, Commitment
from app.models.assignee import Assignee
from app.models.business_object import BusinessObject
from app.models.enums import CommitmentParty, ObjectType, Priority, UniversalStatus, UserRole
from app.models.identity import AppUser
from app.services.work_views import day_bounds

_OPEN = BusinessObject.status.notin_(
    [UniversalStatus.completed, UniversalStatus.cancelled]
)

KIND_DIGEST = "digest"
KIND_DIGEST_MGMT = "digest_mgmt"
KIND_CRITICAL_UNASSIGNED = "critical_unassigned"
KIND_CRITICAL_OVERDUE_RFQ = "critical_overdue_rfq"
KIND_CRITICAL_SERVICE = "critical_service"

CRITICAL_KINDS = frozenset(
    {
        KIND_CRITICAL_UNASSIGNED,
        KIND_CRITICAL_OVERDUE_RFQ,
        KIND_CRITICAL_SERVICE,
    }
)


@dataclass
class UserDigestCounts:
    overdue: int
    due_today: int
    new_rfqs: int
    customer_responses_pending: int

    @property
    def total(self) -> int:
        return (
            self.overdue
            + self.due_today
            + self.new_rfqs
            + self.customer_responses_pending
        )

    def body(self) -> str:
        return (
            f"{self.overdue} overdue · {self.due_today} due today · "
            f"{self.new_rfqs} new RFQs · {self.customer_responses_pending} "
            f"customer responses pending"
        )


@dataclass
class ManagementDigestCounts:
    pipeline_value: Decimal
    overdue: int
    unowned: int
    critical_service: int
    waiting_external: int
    waiting_internal: int
    overdue_vps_commitments: int = 0

    def body(self) -> str:
        waiting = self.waiting_external + self.waiting_internal
        return (
            f"Pipeline ₹{self.pipeline_value:,.0f} · {self.overdue} overdue · "
            f"{self.unowned} unowned · {self.critical_service} critical service · "
            f"{waiting} waiting "
            f"(ext {self.waiting_external} / int {self.waiting_internal}) · "
            f"{self.overdue_vps_commitments} overdue VPS promises"
        )


def _count(db: Session, *clauses: Any) -> int:
    q = select(func.count()).select_from(BusinessObject)
    for c in clauses:
        q = q.where(c)
    return int(db.execute(q).scalar() or 0)


def assignee_ids_for_user(db: Session, user: AppUser) -> list[uuid.UUID]:
    return list(
        db.execute(
            select(Assignee.id).where(
                func.lower(Assignee.email) == user.email.lower(),
                Assignee.is_active.is_(True),
            )
        )
        .scalars()
        .all()
    )


def mine_clause(db: Session, user: AppUser):
    """Match My Work: next_action_owner_id OR assignee(s) for this login email."""
    assignee_ids = assignee_ids_for_user(db, user)
    mine = BusinessObject.next_action_owner_id == user.id
    if assignee_ids:
        mine = or_(mine, BusinessObject.owner_id.in_(assignee_ids))
    return mine


def user_digest_counts(
    db: Session, user: AppUser, *, now: datetime | None = None
) -> UserDigestCounts:
    now = now or datetime.now(timezone.utc)
    start_today, end_today, _ = day_bounds(now)
    mine = mine_clause(db, user)
    overdue = _count(db, mine, BusinessObject.due_at < now, _OPEN)
    due_today = _count(
        db,
        mine,
        BusinessObject.due_at >= start_today,
        BusinessObject.due_at < end_today,
        _OPEN,
    )
    new_rfqs = _count(
        db,
        mine,
        BusinessObject.object_type == ObjectType.rfq,
        BusinessObject.status.in_([UniversalStatus.new, UniversalStatus.triage]),
    )
    customer_pending = _count(
        db,
        mine,
        BusinessObject.object_type == ObjectType.rfq,
        BusinessObject.status == UniversalStatus.waiting_external,
    )
    return UserDigestCounts(
        overdue=overdue,
        due_today=due_today,
        new_rfqs=new_rfqs,
        customer_responses_pending=customer_pending,
    )


def management_digest_counts(
    db: Session, *, now: datetime | None = None
) -> ManagementDigestCounts:
    now = now or datetime.now(timezone.utc)
    pipeline = db.execute(
        select(func.coalesce(func.sum(BusinessObject.estimated_value), 0)).where(
            BusinessObject.object_type == ObjectType.rfq,
            _OPEN,
        )
    ).scalar() or 0
    return ManagementDigestCounts(
        pipeline_value=Decimal(str(pipeline)),
        overdue=_count(db, BusinessObject.due_at < now, _OPEN),
        unowned=_count(db, BusinessObject.owner_id.is_(None), _OPEN),
        critical_service=_count(
            db,
            BusinessObject.object_type == ObjectType.service_request,
            BusinessObject.priority == Priority.critical,
            _OPEN,
        ),
        waiting_external=_count(
            db, BusinessObject.status == UniversalStatus.waiting_external
        ),
        waiting_internal=_count(
            db, BusinessObject.status == UniversalStatus.waiting_internal
        ),
        overdue_vps_commitments=int(
            db.execute(
                select(func.count())
                .select_from(Commitment)
                .where(
                    Commitment.party == CommitmentParty.vps,
                    Commitment.status == "open",
                    Commitment.due_at.is_not(None),
                    Commitment.due_at < now,
                )
            ).scalar()
            or 0
        ),
    )


def _managers(db: Session) -> list[AppUser]:
    return list(
        db.execute(
            select(AppUser).where(
                AppUser.is_active.is_(True),
                AppUser.role.in_([UserRole.manager, UserRole.admin]),
            )
        )
        .scalars()
        .all()
    )


def _has_open_critical(
    db: Session, *, user_id: uuid.UUID, object_id: uuid.UUID, kind: str
) -> bool:
    row = db.execute(
        select(Notification.id)
        .where(
            Notification.user_id == user_id,
            Notification.object_id == object_id,
            Notification.kind == kind,
            Notification.is_read.is_(False),
        )
        .limit(1)
    ).scalar_one_or_none()
    return row is not None


def notify_critical(
    db: Session,
    *,
    user_id: uuid.UUID,
    kind: str,
    title: str,
    body: str | None,
    object_id: uuid.UUID | None,
) -> bool:
    """Create a critical notification unless an unread one already exists for this object+kind."""
    if kind not in CRITICAL_KINDS:
        raise ValueError(f"Invalid critical kind: {kind}")
    if object_id is not None and _has_open_critical(
        db, user_id=user_id, object_id=object_id, kind=kind
    ):
        return False
    db.add(
        Notification(
            user_id=user_id,
            kind=kind,
            title=title,
            body=body,
            object_id=object_id,
        )
    )
    return True


def _recipient_user_ids_for_object(db: Session, obj: BusinessObject) -> list[uuid.UUID]:
    """Owner (via assignee email → app_user) + next_action_owner + managers for unowned."""
    recipients: set[uuid.UUID] = set()
    if obj.next_action_owner_id:
        recipients.add(obj.next_action_owner_id)
    if obj.owner_id:
        assignee = db.get(Assignee, obj.owner_id)
        if assignee and assignee.email:
            uid = db.execute(
                select(AppUser.id).where(
                    func.lower(AppUser.email) == assignee.email.lower(),
                    AppUser.is_active.is_(True),
                )
            ).scalar_one_or_none()
            if uid:
                recipients.add(uid)
    if not obj.owner_id:
        for m in _managers(db):
            recipients.add(m.id)
    # Always include managers for critical exceptions (quiet but visible to leadership)
    for m in _managers(db):
        recipients.add(m.id)
    return list(recipients)


def is_critical_service(obj: BusinessObject) -> bool:
    return (
        obj.object_type == ObjectType.service_request
        and obj.priority == Priority.critical
        and obj.status not in (UniversalStatus.completed, UniversalStatus.cancelled)
    )


def is_unassigned_critical(obj: BusinessObject) -> bool:
    return (
        obj.owner_id is None
        and obj.priority == Priority.critical
        and obj.status not in (UniversalStatus.completed, UniversalStatus.cancelled)
    )


def is_overdue_high_value_rfq(obj: BusinessObject, *, now: datetime | None = None) -> bool:
    """High-value = high/critical priority RFQ past due (docs/02 §8)."""
    now = now or datetime.now(timezone.utc)
    if obj.object_type != ObjectType.rfq:
        return False
    if obj.status in (UniversalStatus.completed, UniversalStatus.cancelled):
        return False
    if obj.priority not in (Priority.high, Priority.critical):
        return False
    if obj.due_at is None or obj.due_at >= now:
        return False
    return True


def evaluate_critical_for_object(
    db: Session, obj: BusinessObject, *, now: datetime | None = None
) -> int:
    """Immediate critical alerts for one object. Returns number of notifications created."""
    now = now or datetime.now(timezone.utc)
    created = 0
    recipients = _recipient_user_ids_for_object(db, obj)

    if is_unassigned_critical(obj):
        for uid in recipients:
            if notify_critical(
                db,
                user_id=uid,
                kind=KIND_CRITICAL_UNASSIGNED,
                title=f"Unassigned critical: {obj.code}",
                body=obj.title,
                object_id=obj.id,
            ):
                created += 1

    if is_overdue_high_value_rfq(obj, now=now):
        for uid in recipients:
            if notify_critical(
                db,
                user_id=uid,
                kind=KIND_CRITICAL_OVERDUE_RFQ,
                title=f"Overdue high-value RFQ: {obj.code}",
                body=obj.title,
                object_id=obj.id,
            ):
                created += 1

    if is_critical_service(obj):
        for uid in recipients:
            if notify_critical(
                db,
                user_id=uid,
                kind=KIND_CRITICAL_SERVICE,
                title=f"Critical service: {obj.code}",
                body=obj.title,
                object_id=obj.id,
            ):
                created += 1

    return created


def scan_critical_alerts(db: Session, *, now: datetime | None = None) -> int:
    """Scheduled backstop: find critical exceptions and notify (deduped)."""
    now = now or datetime.now(timezone.utc)
    created = 0
    rows = db.execute(
        select(BusinessObject).where(
            _OPEN,
            or_(
                and_(
                    BusinessObject.owner_id.is_(None),
                    BusinessObject.priority == Priority.critical,
                ),
                and_(
                    BusinessObject.object_type == ObjectType.rfq,
                    BusinessObject.due_at < now,
                    BusinessObject.priority.in_([Priority.high, Priority.critical]),
                ),
                and_(
                    BusinessObject.object_type == ObjectType.service_request,
                    BusinessObject.priority == Priority.critical,
                ),
            ),
        )
    ).scalars().all()
    for obj in rows:
        created += evaluate_critical_for_object(db, obj, now=now)
    return created


def run_daily_digests(db: Session, *, now: datetime | None = None) -> dict[str, int]:
    """Create per-user + management digests. Skip empty personal digests."""
    now = now or datetime.now(timezone.utc)
    users = list(
        db.execute(select(AppUser).where(AppUser.is_active.is_(True))).scalars().all()
    )
    personal = 0
    management = 0
    mgmt_counts = management_digest_counts(db, now=now)
    mgmt_body = mgmt_counts.body()

    for user in users:
        counts = user_digest_counts(db, user, now=now)
        if counts.total > 0:
            db.add(
                Notification(
                    user_id=user.id,
                    kind=KIND_DIGEST,
                    title="Daily work digest",
                    body=counts.body(),
                )
            )
            personal += 1

        if user.role in (UserRole.manager, UserRole.admin):
            db.add(
                Notification(
                    user_id=user.id,
                    kind=KIND_DIGEST_MGMT,
                    title="Management digest",
                    body=mgmt_body,
                )
            )
            management += 1

    return {"personal_digests": personal, "management_digests": management}


def run_digest_notify_job(db: Session, *, now: datetime | None = None) -> dict[str, Any]:
    """Full daily job: digests + critical backstop scan."""
    now = now or datetime.now(timezone.utc)
    digests = run_daily_digests(db, now=now)
    critical = scan_critical_alerts(db, now=now)
    return {
        "status": "ok",
        **digests,
        "critical_created": critical,
        "notifications_created": digests["personal_digests"]
        + digests["management_digests"]
        + critical,
    }
