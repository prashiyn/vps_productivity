"""Classification nudge rules: promote Suggested → Pre-confirmed (docs/06 §6).

Rules corroborate an AI category with mailbox + min confidence. They never invent
or override the classifier label.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.activity import ClassificationRule, RawEmail, RawEmailMailbox
from app.services.confidence_gate import GateOutcome


def normalize_mailbox(value: str | None) -> str:
    return (value or "").strip().lower()


def mailbox_matches(rule_mailbox: str | None, mailboxes: list[str]) -> bool:
    """True if rule has no mailbox filter, or any sighting matches (full or local-part)."""
    want = normalize_mailbox(rule_mailbox)
    if not want:
        return True
    want_local = want.split("@", 1)[0] if "@" in want else want
    for mb in mailboxes:
        got = normalize_mailbox(mb)
        if not got:
            continue
        if got == want:
            return True
        got_local = got.split("@", 1)[0] if "@" in got else got
        if got_local == want_local:
            return True
    return False


def mailboxes_by_object(
    rows: list[RawEmail],
    per_email: dict,
) -> dict:
    """Union of mailboxes per business object across the triage candidate set.

    A rule matches if any copy of the object was seen in the rule mailbox, so
    sibling emails are not left behind in Suggested.
    """
    out: dict = {}
    for raw in rows:
        if raw.object_id is None:
            continue
        seen = out.setdefault(raw.object_id, [])
        for mb in per_email.get(raw.id, []):
            if mb and mb not in seen:
                seen.append(mb)
        if raw.first_mailbox and raw.first_mailbox not in seen:
            seen.append(raw.first_mailbox)
    return out


def mailboxes_for_raw(db: Session, raw: RawEmail) -> list[str]:
    rows = list(
        db.execute(
            select(RawEmailMailbox.mailbox).where(RawEmailMailbox.raw_email_id == raw.id)
        )
        .scalars()
        .all()
    )
    out = [str(m) for m in rows if m]
    if raw.first_mailbox and raw.first_mailbox not in out:
        out.append(raw.first_mailbox)
    return out


def match_classification_rule(
    db: Session,
    *,
    category: str | None,
    confidence: float | None,
    mailboxes: list[str],
) -> ClassificationRule | None:
    """First active rule (by created_at) that matches category + confidence + mailbox."""
    cat = (category or "").strip().upper().replace(" ", "_")
    if not cat or cat in {"UNKNOWN", "FOLLOW_UP"}:
        return None
    try:
        conf = float(confidence) if confidence is not None else None
    except (TypeError, ValueError):
        return None
    if conf is None:
        return None

    rules = list(
        db.execute(
            select(ClassificationRule)
            .where(ClassificationRule.is_active.is_(True))
            .order_by(ClassificationRule.created_at.asc())
        )
        .scalars()
        .all()
    )
    for rule in rules:
        rule_cat = (rule.match_category or "").strip().upper().replace(" ", "_")
        if rule_cat != cat:
            continue
        try:
            floor = float(rule.min_confidence)
        except (TypeError, ValueError):
            floor = 0.80
        if conf < floor:
            continue
        if not mailbox_matches(rule.match_mailbox, mailboxes):
            continue
        return rule
    return None


def maybe_promote_gate(
    db: Session,
    *,
    outcome: GateOutcome,
    category: str | None,
    confidence: float | None,
    mailboxes: list[str],
) -> tuple[GateOutcome, ClassificationRule | None]:
    """Promote suggested → pre_confirmed when a classification rule matches."""
    if outcome != GateOutcome.suggested:
        return outcome, None
    rule = match_classification_rule(
        db, category=category, confidence=confidence, mailboxes=mailboxes
    )
    if rule is None:
        return outcome, None
    promote = (rule.promote_to or "pre_confirmed").strip().lower()
    if promote != GateOutcome.pre_confirmed.value:
        return outcome, None
    return GateOutcome.pre_confirmed, rule


def rule_id_str(rule: ClassificationRule | None) -> str | None:
    if rule is None:
        return None
    return str(rule.id) if isinstance(rule.id, UUID) else str(rule.id)
