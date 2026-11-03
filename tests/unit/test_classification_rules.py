"""Classification nudge rules: Suggested → Pre-confirmed."""

from __future__ import annotations

import uuid
from decimal import Decimal
from types import SimpleNamespace

from sqlalchemy.orm import Session

from app.api.triage import _confidence_bucket
from app.models.activity import ClassificationRule
from app.models.enums import ObjectType
from app.services.classification_rules import (
    mailbox_matches,
    match_classification_rule,
    maybe_promote_gate,
)
from app.services.confidence_gate import GateOutcome
from app.services.object_engine import create_business_object


def _rule(
    db: Session,
    *,
    category: str = "FINANCE_ACCOUNTS",
    mailbox: str | None = "accounts@vpstechnics.in",
    min_confidence: float = 0.80,
) -> ClassificationRule:
    row = ClassificationRule(
        name=f"test-{uuid.uuid4().hex[:8]}",
        match_category=category,
        match_mailbox=mailbox,
        min_confidence=Decimal(str(min_confidence)),
        promote_to="pre_confirmed",
        is_active=True,
    )
    db.add(row)
    db.flush()
    return row


def test_mailbox_matches_full_and_local():
    assert mailbox_matches("accounts@vpstechnics.in", ["accounts@vpstechnics.in"])
    assert mailbox_matches("accounts@vpstechnics.in", ["accounts"])
    assert mailbox_matches("accounts", ["accounts@vpstechnics.in"])
    assert not mailbox_matches("accounts@vpstechnics.in", ["sales@vpstechnics.in"])
    assert mailbox_matches(None, ["sales@vpstechnics.in"])
    assert mailbox_matches("", ["anything"])


def test_match_classification_rule_happy_path(db_session: Session):
    _rule(db_session)
    hit = match_classification_rule(
        db_session,
        category="FINANCE_ACCOUNTS",
        confidence=0.85,
        mailboxes=["accounts@vpstechnics.in"],
    )
    assert hit is not None
    assert hit.match_category == "FINANCE_ACCOUNTS"


def test_match_rejects_wrong_mailbox_category_or_floor(db_session: Session):
    _rule(db_session, min_confidence=0.80)
    assert (
        match_classification_rule(
            db_session,
            category="FINANCE_ACCOUNTS",
            confidence=0.85,
            mailboxes=["sales@vpstechnics.in"],
        )
        is None
    )
    assert (
        match_classification_rule(
            db_session,
            category="RFQ",
            confidence=0.99,
            mailboxes=["accounts@vpstechnics.in"],
        )
        is None
    )
    assert (
        match_classification_rule(
            db_session,
            category="FINANCE_ACCOUNTS",
            confidence=0.79,
            mailboxes=["accounts@vpstechnics.in"],
        )
        is None
    )


def test_maybe_promote_gate_suggested_only(db_session: Session):
    _rule(db_session)
    mailboxes = ["accounts@vpstechnics.in"]
    out, rule = maybe_promote_gate(
        db_session,
        outcome=GateOutcome.suggested,
        category="FINANCE_ACCOUNTS",
        confidence=0.88,
        mailboxes=mailboxes,
    )
    assert out == GateOutcome.pre_confirmed
    assert rule is not None

    kept, none_rule = maybe_promote_gate(
        db_session,
        outcome=GateOutcome.needs_review,
        category="FINANCE_ACCOUNTS",
        confidence=0.88,
        mailboxes=mailboxes,
    )
    assert kept == GateOutcome.needs_review
    assert none_rule is None


def test_object_mailbox_union_promotes_sibling_copy():
    """A thread seen in the rule mailbox leaves Suggested even via another copy."""
    from types import SimpleNamespace
    from app.services.classification_rules import mailboxes_by_object

    oid = uuid.uuid4()
    accounts = SimpleNamespace(
        id=uuid.uuid4(), object_id=oid, first_mailbox="accounts@vpstechnics.in"
    )
    aithal = SimpleNamespace(
        id=uuid.uuid4(), object_id=oid, first_mailbox="aithal@vpstechnics.in"
    )
    union = mailboxes_by_object(
        [accounts, aithal],
        {accounts.id: ["accounts@vpstechnics.in"], aithal.id: ["aithal@vpstechnics.in"]},
    )
    assert "accounts@vpstechnics.in" in union[oid]
    assert "aithal@vpstechnics.in" in union[oid]


def test_triage_bucket_promotes_suggested_band(db_session: Session):
    _rule(db_session)
    raw = SimpleNamespace(object_id=uuid.uuid4())
    assert (
        _confidence_bucket(
            raw,  # type: ignore[arg-type]
            "FINANCE_ACCOUNTS",
            0.85,
            auto=0.95,
            suggest=0.80,
            db=db_session,
            mailboxes=["accounts@vpstechnics.in"],
        )
        == "pre_confirmed"
    )
    assert (
        _confidence_bucket(
            raw,  # type: ignore[arg-type]
            "FINANCE_ACCOUNTS",
            0.85,
            auto=0.95,
            suggest=0.80,
            db=db_session,
            mailboxes=["sales@vpstechnics.in"],
        )
        == "suggested"
    )


def test_create_object_still_works_with_finance_type(db_session: Session):
    obj = create_business_object(
        db_session,
        object_type=ObjectType.finance_accounts,
        title="Invoice follow-up",
        primary_category="FINANCE_ACCOUNTS",
        summary_family="finance_accounts",
    )
    db_session.flush()
    assert obj.code.startswith("FIN-")
    assert obj.primary_category == "FINANCE_ACCOUNTS"
