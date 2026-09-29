"""Quotation sent detection + silence follow-up for RFQs.

Rules (product):
- Auto or manual: set rfq_details.quotation_sent_at when VPS sends a quote.
- On quote sent: status → waiting_external.
- After N days (default 3) with no external reply: follow-up tag.
- External customer reply after quote sent: clear follow-up tag.
"""

from __future__ import annotations

import logging
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.activity import Activity, RawEmail
from app.models.business_object import BusinessObject
from app.models.details import RfqDetails
from app.models.enums import ActivityType, ObjectType, SourceType, UniversalStatus
from app.services.object_engine import change_status
from app.services.party_company import domain_from_email, is_internal_domain
from app.services.classification_label import follow_up_flags_for

logger = logging.getLogger(__name__)

_QUOTE_TEXT_RE = re.compile(
    r"\b("
    r"quotation|quote|budgetary|budgetory|budget\s*quote|"
    r"proforma|commercial\s+offer|price\s+offer|our\s+offer"
    r")\b",
    re.IGNORECASE,
)
_QUOTE_OFFER_RE = re.compile(
    r"("
    r"please\s+find\s+(our\s+)?(attached\s+)?(quotation|quote|offer)|"
    r"attached\s+(is\s+)?(our\s+)?(quotation|quote|offer)|"
    r"our\s+(budgetary\s+)?(quotation|quote)|"
    r"herewith\s+(our\s+)?(quotation|quote)|"
    r"submitting\s+(our\s+)?(quotation|quote)|"
    r"revised\s+quotation|"
    r"quotation\s+for\s+your\s+"
    r")",
    re.IGNORECASE,
)
_QUOTE_FILE_RE = re.compile(
    r"(quotation|quote|budgetary|budgetory|proforma|commercial)",
    re.IGNORECASE,
)
_FWD_SUBJECT_RE = re.compile(r"^\s*(fwd|fw|forward)\s*:", re.IGNORECASE)


def looks_like_quotation_outbound(raw: RawEmail) -> bool:
    """True when this message is likely a VPS-sent quotation (not a forwarded RFQ)."""
    if not is_internal_email(raw.from_email):
        return False

    # Must involve at least one external recipient
    recipients = list(raw.to_emails or []) + list(raw.cc_emails or [])
    has_external_recipient = any(not is_internal_email(a) for a in recipients if a)
    if not has_external_recipient:
        return False

    subject = raw.subject or ""
    body = raw.body_text or ""
    blob = f"{subject}\n{body}"

    has_quote_file = False
    for att in raw.attachments or []:
        name = ""
        if isinstance(att, dict):
            name = str(att.get("filename") or att.get("name") or "")
        elif isinstance(att, str):
            name = att
        if name and _QUOTE_FILE_RE.search(name):
            has_quote_file = True
            break

    offer_language = bool(_QUOTE_OFFER_RE.search(blob))
    # Forwarded inbound RFQs ("Fwd: Budgetory quotation …") are not our quote
    if _FWD_SUBJECT_RE.match(subject) and not offer_language and not has_quote_file:
        return False

    if offer_language or has_quote_file:
        return True
    # Subject alone is weak; require quote word + not a bare forward
    if _QUOTE_TEXT_RE.search(subject) and not _FWD_SUBJECT_RE.match(subject):
        return True
    return False


TERMINAL = frozenset({UniversalStatus.completed, UniversalStatus.cancelled})


def silence_days() -> int:
    return max(1, int(get_settings().quotation_follow_up_silence_days))


def is_internal_email(email: str | None) -> bool:
    return is_internal_domain(domain_from_email(email))


def ensure_rfq_details(db: Session, obj: BusinessObject) -> RfqDetails | None:
    if obj.object_type != ObjectType.rfq:
        return None
    details = db.get(RfqDetails, obj.id)
    if details is None:
        details = RfqDetails(object_id=obj.id)
        db.add(details)
        db.flush()
    return details


def set_follow_up_tag(
    db: Session,
    obj: BusinessObject,
    *,
    enabled: bool,
    reason: str,
    changed_by: uuid.UUID | None = None,
    source: SourceType = SourceType.system,
) -> None:
    db.add(
        Activity(
            object_id=obj.id,
            user_id=changed_by,
            activity_type=ActivityType.note,
            source_type_val=source,
            description="Follow-up tag set" if enabled else "Follow-up tag cleared",
            ai_interpretation={
                "tag_update": {"follow_up": enabled},
                "reason": reason,
            },
        )
    )


def mark_quotation_sent(
    db: Session,
    obj: BusinessObject,
    sent_at: datetime | None = None,
    *,
    source: str = "manual",
    changed_by: uuid.UUID | None = None,
    raw_email_id: uuid.UUID | None = None,
) -> bool:
    """Record quotation sent; set waiting_external. Returns True if newly set/updated."""
    details = ensure_rfq_details(db, obj)
    if details is None:
        return False

    when = sent_at or datetime.now(timezone.utc)
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)

    newly = details.quotation_sent_at is None
    if details.quotation_sent_at is None or when < details.quotation_sent_at:
        details.quotation_sent_at = when

    if obj.status not in TERMINAL and obj.status != UniversalStatus.waiting_external:
        change_status(db, obj, UniversalStatus.waiting_external, changed_by=changed_by)

    if not obj.next_action or newly:
        obj.next_action = obj.next_action or "Follow up with customer on quotation"

    db.add(
        Activity(
            object_id=obj.id,
            user_id=changed_by,
            activity_type=ActivityType.note,
            source_type_val=SourceType.manual if source == "manual" else SourceType.system,
            source_ref=str(raw_email_id) if raw_email_id else None,
            description=f"Quotation marked sent ({source})",
            occurred_at=when,
            ai_interpretation={
                "quotation_sent": True,
                "source": source,
                "quotation_sent_at": when.isoformat(),
            },
        )
    )
    return True


def maybe_detect_quotation_sent_from_email(
    db: Session,
    obj: BusinessObject,
    raw: RawEmail,
) -> bool:
    if obj.object_type != ObjectType.rfq:
        return False
    if not looks_like_quotation_outbound(raw):
        return False
    return mark_quotation_sent(
        db,
        obj,
        sent_at=raw.received_at,
        source="email_auto",
        raw_email_id=raw.id,
    )


def handle_external_reply_after_quote(
    db: Session,
    obj: BusinessObject,
    raw: RawEmail,
) -> bool:
    """If customer replies after quote sent, clear follow-up tag."""
    if obj.object_type != ObjectType.rfq:
        return False
    if is_internal_email(raw.from_email):
        return False
    details = db.get(RfqDetails, obj.id)
    if details is None or details.quotation_sent_at is None:
        return False
    received = raw.received_at or datetime.now(timezone.utc)
    if received.tzinfo is None:
        received = received.replace(tzinfo=timezone.utc)
    sent = details.quotation_sent_at
    if sent.tzinfo is None:
        sent = sent.replace(tzinfo=timezone.utc)
    if received <= sent:
        return False
    set_follow_up_tag(
        db,
        obj,
        enabled=False,
        reason="customer_replied_after_quotation",
    )
    return True


def _latest_external_inbound_after(
    db: Session, object_id: uuid.UUID, after: datetime
) -> datetime | None:
    emails = (
        db.execute(select(RawEmail).where(RawEmail.object_id == object_id))
        .scalars()
        .all()
    )
    latest: datetime | None = None
    for raw in emails:
        if is_internal_email(raw.from_email):
            continue
        ts = raw.received_at
        if ts is None:
            continue
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        after_cmp = after if after.tzinfo else after.replace(tzinfo=timezone.utc)
        if ts > after_cmp and (latest is None or ts > latest):
            latest = ts
    return latest


def backfill_quotation_sent_from_emails(db: Session) -> int:
    """Scan RFQ-linked emails for outbound quotes missing quotation_sent_at."""
    objs = (
        db.execute(
            select(BusinessObject).where(
                BusinessObject.object_type == ObjectType.rfq,
                BusinessObject.status.notin_(list(TERMINAL)),
            )
        )
        .scalars()
        .all()
    )
    updated = 0
    for obj in objs:
        details = ensure_rfq_details(db, obj)
        if details is None:
            continue
        emails = (
            db.execute(select(RawEmail).where(RawEmail.object_id == obj.id))
            .scalars()
            .all()
        )
        quote_times = [
            raw.received_at
            for raw in emails
            if looks_like_quotation_outbound(raw) and raw.received_at is not None
        ]
        if not quote_times:
            continue
        earliest = min(quote_times)
        if details.quotation_sent_at is None or earliest < details.quotation_sent_at:
            mark_quotation_sent(
                db,
                obj,
                sent_at=earliest,
                source="email_backfill",
            )
            updated += 1
    return updated


def evaluate_quotation_silence(db: Session) -> dict[str, Any]:
    """Mark follow-up on RFQs with quote sent and no external reply for N days."""
    days = silence_days()
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(days=days)

    backfilled = backfill_quotation_sent_from_emails(db)
    db.flush()

    rows = (
        db.execute(
            select(BusinessObject, RfqDetails)
            .join(RfqDetails, RfqDetails.object_id == BusinessObject.id)
            .where(
                BusinessObject.object_type == ObjectType.rfq,
                BusinessObject.status.notin_(list(TERMINAL)),
                RfqDetails.quotation_sent_at.is_not(None),
                RfqDetails.quotation_sent_at <= cutoff,
            )
        )
        .all()
    )

    marked = 0
    skipped_reply = 0
    already = 0
    existing_flags = follow_up_flags_for(db, [obj.id for obj, _ in rows])
    for obj, details in rows:
        sent_at = details.quotation_sent_at
        assert sent_at is not None
        if _latest_external_inbound_after(db, obj.id, sent_at) is not None:
            skipped_reply += 1
            continue
        if existing_flags.get(obj.id):
            already += 1
            continue
        if obj.status not in TERMINAL and obj.status != UniversalStatus.waiting_external:
            change_status(db, obj, UniversalStatus.waiting_external)
        set_follow_up_tag(
            db,
            obj,
            enabled=True,
            reason=f"no_customer_reply_for_{days}d_after_quotation",
        )
        if not obj.next_action:
            obj.next_action = "Follow up with customer on quotation"
        marked += 1

    db.commit()
    return {
        "silence_days": days,
        "backfilled_quotation_sent": backfilled,
        "follow_up_marked": marked,
        "already_follow_up": already,
        "skipped_had_reply": skipped_reply,
        "candidates": len(rows),
    }
