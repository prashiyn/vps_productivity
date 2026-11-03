"""Ensure mailbox-derived assignees exist; Admin may add manual ones."""

from __future__ import annotations

import logging
import uuid

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.activity import RawEmailMailbox
from app.models.assignee import Assignee

logger = logging.getLogger(__name__)


def _normalize_email(email: str) -> str:
    return (email or "").strip().lower()


def local_part(email: str) -> str:
    e = _normalize_email(email)
    return e.split("@", 1)[0] if "@" in e else e


def _find_by_email(db: Session, email: str) -> Assignee | None:
    """Case-insensitive lookup (emails are stored lowercased)."""
    return db.execute(
        select(Assignee).where(func.lower(Assignee.email) == email)
    ).scalar_one_or_none()


def sync_mailbox_assignees(db: Session) -> int:
    """Upsert assignees from GMAIL_MAILBOXES + distinct raw_email_mailbox rows.

    Idempotent: if the address already exists (Admin manual or prior mailbox
    seed), do not insert again and do not error — only ensure it stays active
    and the email is normalized. Preserves Admin-provided display names.

    Mailbox-sourced assignees that are no longer in the configured / ingested
    set are deactivated so stale addresses disappear from Admin + filters.

    Returns number of newly created rows.
    """
    settings = get_settings()
    emails: set[str] = set()
    for m in settings.mailbox_list:
        if m.strip():
            emails.add(_normalize_email(m))
    for row in db.execute(select(RawEmailMailbox.mailbox).distinct()).scalars():
        if row:
            emails.add(_normalize_email(row))

    created = 0
    for email in sorted(emails):
        if not email or "@" not in email:
            continue
        existing = _find_by_email(db, email)
        if existing:
            # Already in Admin (or prior sync) — never duplicate / never fail.
            if existing.email != email:
                existing.email = email
            if not existing.is_active:
                existing.is_active = True
                logger.info(
                    "sync_mailbox_assignees: reactivated existing assignee %s (source=%s)",
                    email,
                    existing.source,
                )
            continue

        # Insert only if missing; ON CONFLICT skips races / duplicates safely.
        result = db.execute(
            insert(Assignee)
            .values(
                id=uuid.uuid4(),
                name=local_part(email),
                email=email,
                source="mailbox",
                is_active=True,
            )
            .on_conflict_do_nothing(constraint="uq_assignee_email")
            .returning(Assignee.id)
        )
        if result.first() is not None:
            created += 1
            logger.info("sync_mailbox_assignees: created mailbox assignee %s", email)
        else:
            # Lost the race or row appeared under different casing — reconcile.
            existing = _find_by_email(db, email)
            if existing:
                if existing.email != email:
                    existing.email = email
                if not existing.is_active:
                    existing.is_active = True

    # Drop stale mailbox seeds that are no longer configured or ingested.
    stale = db.execute(
        select(Assignee).where(
            Assignee.source == "mailbox",
            Assignee.is_active.is_(True),
        )
    ).scalars().all()
    for row in stale:
        if _normalize_email(row.email) not in emails:
            row.is_active = False
            logger.info("sync_mailbox_assignees: deactivated stale mailbox %s", row.email)

    if created:
        db.flush()
    return created


def list_active_assignees(db: Session, *, sync: bool = True) -> list[Assignee]:
    """Active assignees shown in owner droplists (excludes show_in_picker=false)."""
    if sync:
        sync_mailbox_assignees(db)
        db.commit()
    return list(
        db.execute(
            select(Assignee)
            .where(
                Assignee.is_active.is_(True),
                Assignee.show_in_picker.is_(True),
            )
            .order_by(Assignee.source.asc(), Assignee.name.asc(), Assignee.email.asc())
        )
        .scalars()
        .all()
    )
