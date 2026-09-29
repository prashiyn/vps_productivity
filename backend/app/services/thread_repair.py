"""Repair email-thread → business-object consistency.

Same Gmail/RFC thread must map to one business object. Historical runs could
create extras when the classifier did not flag is_follow_up / is_reply.
"""

from __future__ import annotations

import logging
import uuid
from collections import defaultdict
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.activity import Activity, RawEmail
from app.models.business_object import BusinessObject
from app.models.enums import ActivityType, UniversalStatus
from app.services.object_documents import link_documents_for_raw_email

logger = logging.getLogger(__name__)


def backfill_email_activity_timestamps(db: Session) -> int:
    """Set activity.occurred_at from raw_email.received_at for email activities."""
    activities = (
        db.execute(
            select(Activity).where(
                Activity.activity_type.in_(
                    [ActivityType.email_received, ActivityType.email_sent]
                ),
                Activity.source_ref.is_not(None),
            )
        )
        .scalars()
        .all()
    )
    updated = 0
    for act in activities:
        try:
            rid = uuid.UUID(str(act.source_ref))
        except ValueError:
            continue
        raw = db.get(RawEmail, rid)
        if raw is None or raw.received_at is None:
            continue
        if act.occurred_at != raw.received_at:
            act.occurred_at = raw.received_at
            updated += 1
    db.commit()
    return updated


def consolidate_split_threads(db: Session) -> dict[str, int]:
    """Move emails/activities from sibling objects onto the canonical thread object.

    Canonical = object linked to the earliest received_at email in the thread.
    Orphan objects left with zero emails are cancelled.
    """
    rows = db.execute(
        select(RawEmail.thread_id, RawEmail.id, RawEmail.object_id, RawEmail.received_at)
        .where(
            RawEmail.thread_id.is_not(None),
            RawEmail.object_id.is_not(None),
        )
        .order_by(RawEmail.received_at.asc().nulls_last())
    ).all()

    by_thread: dict[uuid.UUID, list] = defaultdict(list)
    for thread_id, email_id, object_id, received_at in rows:
        by_thread[thread_id].append((email_id, object_id, received_at))

    threads_fixed = 0
    emails_moved = 0
    activities_moved = 0
    objects_cancelled = 0

    for thread_id, members in by_thread.items():
        object_ids = {oid for _, oid, _ in members}
        if len(object_ids) < 2:
            continue

        # Earliest email wins
        members_sorted = sorted(
            members,
            key=lambda m: m[2] or datetime.max.replace(tzinfo=timezone.utc),
        )
        canonical_id = members_sorted[0][1]
        sibling_ids = object_ids - {canonical_id}
        threads_fixed += 1

        for email_id, object_id, _ in members:
            if object_id == canonical_id:
                raw = db.get(RawEmail, email_id)
                if raw:
                    link_documents_for_raw_email(db, raw)
                continue
            raw = db.get(RawEmail, email_id)
            if raw is None:
                continue
            raw.object_id = canonical_id
            emails_moved += 1
            link_documents_for_raw_email(db, raw)

        db.flush()

        # Move activities that belong to sibling objects onto canonical
        for sib_id in sibling_ids:
            acts = (
                db.execute(select(Activity).where(Activity.object_id == sib_id))
                .scalars()
                .all()
            )
            for act in acts:
                # Skip pure reclassify noise on the abandoned object; keep emails/notes.
                interp = act.ai_interpretation or {}
                if (
                    act.activity_type == ActivityType.ai_action
                    and isinstance(interp, dict)
                    and interp.get("reclassify")
                ):
                    continue
                act.object_id = canonical_id
                activities_moved += 1

            db.flush()
            remaining = db.execute(
                select(RawEmail.id).where(RawEmail.object_id == sib_id).limit(1)
            ).first()
            if remaining is None:
                orphan = db.get(BusinessObject, sib_id)
                if orphan is None:
                    continue
                orphan.status = UniversalStatus.cancelled
                orphan.next_action = (
                    f"Merged into {canonical_id} (same email thread)"
                )
                objects_cancelled += 1
                logger.info(
                    "Cancelled duplicate object %s (%s); canonical %s for thread %s",
                    orphan.code,
                    sib_id,
                    canonical_id,
                    thread_id,
                )

    db.commit()
    return {
        "threads_fixed": threads_fixed,
        "emails_moved": emails_moved,
        "activities_moved": activities_moved,
        "objects_cancelled": objects_cancelled,
    }
