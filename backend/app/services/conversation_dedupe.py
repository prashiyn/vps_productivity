"""Conversation coalescing helpers — cross-mailbox bridge + near-duplicate soft gate.

Complements rfc_message_id sightings and same-mailbox gmail_thread_id coalescing
(docs/05–06). Used by ingest (bridge threads) and apply (soft create-gate).
"""

from __future__ import annotations

import hashlib
import logging
import re
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, or_, select, text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.activity import EmailThread, RawEmail, RawEmailMailbox
from app.models.business_object import BusinessObject

logger = logging.getLogger(__name__)

# Namespace for pg_advisory_xact_lock classid (avoid colliding with other app locks).
_ADVISORY_NS_GMAIL_THREAD = 0x57435447  # "WCTG"
_ADVISORY_NS_EMAIL_THREAD = 0x57435454  # "WCTT"

# Subjects too generic to bridge/gate on (false-positive risk).
_GENERIC_SUBJECTS = frozenset(
    {
        "",
        "fyi",
        "enquiry",
        "inquiry",
        "fw",
        "fwd",
        "re",
        "hi",
        "hello",
        "test",
        "reminder",
        "follow up",
        "follow-up",
        "pr required",
        "required bill",
        "bank trf",
        "service visit",
    }
)

_SUBJ_PREFIX_RE = re.compile(
    r"^\s*((re|fw|fwd|aw|sv|antw|wg)\s*:\s*)+",
    re.IGNORECASE,
)
# Outlook/Exchange often injects "[External]" between Re:/Fw: hops, which blocked
# further prefix stripping ("RE: [External]Re: SnO2 samples" ≠ "SnO2 samples").
_EXTERNAL_TAG_RE = re.compile(r"^\s*\[\s*external\s*\]\s*", re.IGNORECASE)
_AUTO_REPLY_RE = re.compile(
    r"^\s*(automatic reply|auto:\s*reply|out of office)\s*:\s*",
    re.IGNORECASE,
)
# Google Calendar personalizes each invitee copy: unique Message-ID, subject
# "Invitation: Title @ Wed … (IST) (Person Name)", and per-recipient body tokens.
_CALENDAR_VERB_RE = re.compile(
    r"^\s*(invitation|accepted|declined|tentative|updated|canceled|cancelled)\s*:\s*",
    re.IGNORECASE,
)
_CALENDAR_WHEN_RE = re.compile(
    r"\s+@\s+.+$",
    re.IGNORECASE,
)
_MEET_CODE_RE = re.compile(
    r"(?:https?://)?meet\.google\.com/([a-z0-9]{3}-[a-z0-9]{4}-[a-z0-9]{3})\b",
    re.IGNORECASE,
)
_WS_RE = re.compile(r"\s+")


def normalize_subject(subject: str | None) -> str:
    """Strip Re:/Fw:/[External]/auto-reply/calendar wrappers until the core subject remains."""
    if not subject:
        return ""
    s = subject.strip()
    # Iterate: Re: may appear again after [External] is removed.
    for _ in range(12):
        nxt = _SUBJ_PREFIX_RE.sub("", s, count=1)
        if nxt != s:
            s = nxt
            continue
        nxt = _EXTERNAL_TAG_RE.sub("", s, count=1)
        if nxt != s:
            s = nxt
            continue
        nxt = _AUTO_REPLY_RE.sub("", s, count=1)
        if nxt != s:
            s = nxt
            continue
        nxt = _CALENDAR_VERB_RE.sub("", s, count=1)
        if nxt != s:
            s = nxt
            continue
        break
    # Drop Google Calendar " @ Wed Nov 4, 2026 … (IST) (Invitee)" tail so every
    # mailbox copy of the same invite normalizes to the event title.
    s = _CALENDAR_WHEN_RE.sub("", s)
    s = _WS_RE.sub(" ", s.strip().lower()).strip()
    return s


def calendar_event_key(*, subject: str | None, body_text: str | None, body_html: str | None = None) -> str | None:
    """Stable key for a Google Calendar / Meet invite across per-recipient copies.

    Prefer the Meet room code (shared across invitees). Fall back to the normalized
    event title when the message looks like a calendar notification.
    """
    blob = f"{body_text or ''}\n{body_html or ''}"
    meet = _MEET_CODE_RE.search(blob)
    if meet:
        return f"meet:{meet.group(1).lower()}"
    subj = (subject or "").strip()
    if not _CALENDAR_VERB_RE.match(subj) and " @ " not in subj:
        return None
    title = normalize_subject(subj)
    if not title or len(title) < 8:
        return None
    return f"cal-title:{title}"


def is_distinctive_subject(subject: str | None, *, min_len: int | None = None) -> bool:
    settings = get_settings()
    min_len = (
        settings.near_duplicate_min_subject_len if min_len is None else min_len
    )
    norm = normalize_subject(subject)
    if len(norm) < min_len:
        return False
    if norm in _GENERIC_SUBJECTS:
        return False
    return True


def body_fingerprint(body_text: str | None, *, prefix: int = 800) -> str | None:
    """Stable fingerprint of leading normalized body text (soft-gate match key)."""
    if not body_text:
        return None
    text = _WS_RE.sub(" ", body_text.strip().lower())
    if len(text) < 40:
        return None
    chunk = text[:prefix]
    return hashlib.sha256(chunk.encode("utf-8")).hexdigest()


def _window_bounds(
    received_at: datetime | None, *, minutes: int | None = None
) -> tuple[datetime, datetime] | None:
    settings = get_settings()
    minutes = settings.near_duplicate_window_minutes if minutes is None else minutes
    now = received_at or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return now - timedelta(minutes=minutes), now + timedelta(minutes=minutes)


def find_cross_mailbox_bridge_thread(
    db: Session,
    *,
    mailbox: str,
    from_email: str | None,
    subject: str | None,
    received_at: datetime | None,
) -> EmailThread | None:
    """Map a CC/Bcc mailbox onto an existing conversation thread from another mailbox.

    Match: same from + distinctive subject within the near-duplicate window, where
    a prior raw_email already has an email_thread. Prefer a hit from another mailbox.
    """
    if not is_distinctive_subject(subject):
        return None
    from_norm = (from_email or "").strip().lower()
    subj_norm = normalize_subject(subject)
    if not from_norm or not subj_norm:
        return None
    bounds = _window_bounds(received_at)
    if bounds is None:
        return None
    start, end = bounds

    candidates = list(
        db.execute(
            select(RawEmail)
            .where(
                func.lower(RawEmail.from_email) == from_norm,
                RawEmail.received_at >= start,
                RawEmail.received_at <= end,
                RawEmail.thread_id.is_not(None),
            )
            .order_by(RawEmail.received_at.asc().nulls_last())
            .limit(40)
        )
        .scalars()
        .all()
    )
    cross_hit: EmailThread | None = None
    any_hit: EmailThread | None = None
    for sibling in candidates:
        if normalize_subject(sibling.subject) != subj_norm or sibling.thread_id is None:
            continue
        thread = db.get(EmailThread, sibling.thread_id)
        if thread is None:
            continue
        other_mailbox = db.execute(
            select(RawEmailMailbox.id)
            .where(
                RawEmailMailbox.raw_email_id == sibling.id,
                RawEmailMailbox.mailbox != mailbox,
            )
            .limit(1)
        ).scalar_one_or_none()
        if other_mailbox is not None:
            return thread
        if any_hit is None:
            any_hit = thread
        # Prefer sibling whose first_mailbox differs from current mailbox
        if sibling.first_mailbox and sibling.first_mailbox.lower() != mailbox.lower():
            cross_hit = thread
    return cross_hit or any_hit


def find_subject_thread_object(
    db: Session, raw: RawEmail, *, days: int = 45
) -> BusinessObject | None:
    """Attach replies to an existing BO by normalized subject (Re:/Fwd: stripped).

    Used when RFC In-Reply-To / Gmail threadId differ (forwarded PO chains, supplier
    replies from a different mailbox) so "Re: PO for Hinges" links to the parent PO
    instead of landing in Needs Review as a new unclassified item.
    """
    if not is_distinctive_subject(raw.subject):
        return None
    subj_norm = normalize_subject(raw.subject)
    if not subj_norm:
        return None
    now = raw.received_at or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    start = now - timedelta(days=days)

    candidates = list(
        db.execute(
            select(RawEmail)
            .where(
                RawEmail.id != raw.id,
                RawEmail.object_id.is_not(None),
                RawEmail.received_at >= start,
                RawEmail.received_at <= now + timedelta(days=1),
            )
            .order_by(RawEmail.received_at.desc().nulls_last())
            .limit(80)
        )
        .scalars()
        .all()
    )
    for sibling in candidates:
        if normalize_subject(sibling.subject) != subj_norm:
            continue
        if sibling.object_id is None:
            continue
        obj = db.get(BusinessObject, sibling.object_id)
        if obj is not None:
            return obj
    return None


def find_calendar_invite_object(db: Session, raw: RawEmail) -> BusinessObject | None:
    """Attach personalized Google Calendar copies to the first object for that event.

    Google mails each invitee a unique Message-ID and slightly different body (eid=
    tokens), so rfc_message_id sightings and body fingerprints do not coalesce them.
    Match on Meet room / normalized calendar title within a multi-day window.
    """
    key = calendar_event_key(
        subject=raw.subject, body_text=raw.body_text, body_html=raw.body_html
    )
    if not key:
        return None
    now = raw.received_at or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    # Invites and RSVPs can arrive hours or days apart.
    start = now - timedelta(days=14)
    end = now + timedelta(days=2)
    # Narrow in SQL — a wide window over all mail would miss the sibling among noise.
    conds = [
        RawEmail.id != raw.id,
        RawEmail.object_id.is_not(None),
        RawEmail.received_at >= start,
        RawEmail.received_at <= end,
    ]
    if key.startswith("meet:"):
        code = key.split(":", 1)[1]
        conds.append(RawEmail.body_text.ilike(f"%meet.google.com/{code}%"))
    else:
        title = key.split(":", 1)[1] if ":" in key else ""
        cal_subj = or_(
            RawEmail.subject.ilike("invitation:%"),
            RawEmail.subject.ilike("accepted:%"),
            RawEmail.subject.ilike("declined:%"),
            RawEmail.subject.ilike("updated:%"),
            RawEmail.subject.ilike("canceled:%"),
            RawEmail.subject.ilike("cancelled:%"),
            RawEmail.subject.ilike("tentative:%"),
        )
        conds.append(cal_subj)
        if title:
            conds.append(RawEmail.subject.ilike(f"%{title}%"))
    candidates = list(
        db.execute(
            select(RawEmail)
            .where(*conds)
            .order_by(RawEmail.received_at.asc().nulls_last())
            .limit(40)
        )
        .scalars()
        .all()
    )
    for sibling in candidates:
        sibling_key = calendar_event_key(
            subject=sibling.subject,
            body_text=sibling.body_text,
            body_html=sibling.body_html,
        )
        if sibling_key != key or sibling.object_id is None:
            continue
        obj = db.get(BusinessObject, sibling.object_id)
        if obj is not None:
            return obj
    return None


def find_near_duplicate_object(
    db: Session, raw: RawEmail
) -> BusinessObject | None:
    """Soft create-gate: attach to an existing BO for a near-duplicate message.

    Requires distinctive subject + same from + time window + matching body fingerprint.
    Returns None when uncertain (callers then create normally).
    """
    if not is_distinctive_subject(raw.subject):
        return None
    from_norm = (raw.from_email or "").strip().lower()
    subj_norm = normalize_subject(raw.subject)
    if not from_norm or not subj_norm:
        return None
    fp = body_fingerprint(raw.body_text)
    if not fp:
        return None
    bounds = _window_bounds(raw.received_at)
    if bounds is None:
        return None
    start, end = bounds

    candidates = list(
        db.execute(
            select(RawEmail)
            .where(
                RawEmail.id != raw.id,
                RawEmail.object_id.is_not(None),
                func.lower(RawEmail.from_email) == from_norm,
                RawEmail.received_at >= start,
                RawEmail.received_at <= end,
            )
            .order_by(RawEmail.received_at.asc().nulls_last())
            .limit(40)
        )
        .scalars()
        .all()
    )
    for sibling in candidates:
        if normalize_subject(sibling.subject) != subj_norm:
            continue
        if body_fingerprint(sibling.body_text) != fp:
            continue
        # Require overlapping To/CC so mass templates to different parties stay separate.
        ta = {
            (a or "").strip().lower()
            for a in list(raw.to_emails or []) + list(raw.cc_emails or [])
            if a
        }
        tb = {
            (a or "").strip().lower()
            for a in list(sibling.to_emails or []) + list(sibling.cc_emails or [])
            if a
        }
        if ta and tb and not (ta & tb):
            continue
        if sibling.object_id:
            obj = db.get(BusinessObject, sibling.object_id)
            if obj is not None:
                return obj
    return None


def count_gmail_thread_multi_object_clusters(db: Session) -> int:
    """Invariant: each (mailbox, gmail_thread_id) should map to ≤1 active object."""
    return int(
        db.execute(
            text(
                """
                SELECT count(*) FROM (
                  SELECT rem.mailbox, rem.gmail_thread_id
                  FROM raw_email_mailbox rem
                  JOIN raw_email re ON re.id = rem.raw_email_id
                  JOIN business_object bo ON bo.id = re.object_id
                  WHERE rem.gmail_thread_id IS NOT NULL
                    AND re.object_id IS NOT NULL
                    AND bo.status NOT IN ('cancelled', 'completed')
                  GROUP BY rem.mailbox, rem.gmail_thread_id
                  HAVING count(DISTINCT re.object_id) > 1
                ) s
                """
            )
        ).scalar()
        or 0
    )


def gmail_thread_sightings_for_raw(db: Session, raw: RawEmail) -> list[tuple[str, str]]:
    """Distinct (mailbox, gmail_thread_id) pairs for a raw email, sorted for lock order."""
    rows = db.execute(
        select(RawEmailMailbox.mailbox, RawEmailMailbox.gmail_thread_id).where(
            RawEmailMailbox.raw_email_id == raw.id,
            RawEmailMailbox.gmail_thread_id.is_not(None),
        )
    ).all()
    keys = {
        ((mailbox or "").strip().lower(), (gtid or "").strip())
        for mailbox, gtid in rows
        if mailbox and gtid
    }
    return sorted(keys)


def advisory_lock_objid(namespace: int, material: str) -> int:
    """Stable signed 32-bit objid for pg_advisory_xact_lock(classid, objid)."""
    digest = hashlib.blake2b(
        f"{namespace}:{material}".encode("utf-8"),
        digest_size=4,
    ).digest()
    return int.from_bytes(digest, "big", signed=True)


def lock_gmail_thread_creates(
    db: Session, keys: list[tuple[str, str]]
) -> None:
    """Serialize BO create across workers for the same Gmail conversation.

    Uses transaction-scoped advisory locks. Callers must re-check
    ``_find_thread_object`` after acquiring locks (double-checked create).
    """
    for mailbox, gtid in keys:
        objid = advisory_lock_objid(
            _ADVISORY_NS_GMAIL_THREAD, f"{mailbox}\0{gtid}"
        )
        db.execute(
            text("SELECT pg_advisory_xact_lock(:classid, :objid)"),
            {"classid": _ADVISORY_NS_GMAIL_THREAD, "objid": objid},
        )
        logger.debug(
            "gmail_thread create lock acquired mailbox=%s gtid=%s",
            mailbox,
            gtid,
        )


def lock_email_thread_create(db: Session, thread_id: uuid.UUID) -> None:
    """Serialize create when messages already share an email_thread row."""
    objid = advisory_lock_objid(_ADVISORY_NS_EMAIL_THREAD, str(thread_id))
    db.execute(
        text("SELECT pg_advisory_xact_lock(:classid, :objid)"),
        {"classid": _ADVISORY_NS_EMAIL_THREAD, "objid": objid},
    )


def lock_conversation_creates(db: Session, raw: RawEmail) -> bool:
    """Acquire create locks for this raw's Gmail / RFC conversation keys.

    Returns True if any lock was taken (caller should re-find thread object).
    """
    locked = False
    keys = gmail_thread_sightings_for_raw(db, raw)
    if keys:
        lock_gmail_thread_creates(db, keys)
        locked = True
    if raw.thread_id is not None:
        lock_email_thread_create(db, raw.thread_id)
        locked = True
    return locked
