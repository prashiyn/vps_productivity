"""Default owner from classifier category."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy.orm import Session

from app.models.activity import AuditLog
from app.models.assignee import Assignee
from app.models.enums import ObjectType
from app.services.object_engine import create_business_object
from app.services.owner_assignment import (
    apply_owner_assignment_rule,
    assign_unowned_for_rule,
    match_owner_assignment_rule,
)
from app.models.activity import OwnerAssignmentRule


@pytest.fixture(autouse=True)
def _isolate_rules(db_session: Session):
    """Hide rules already saved in the dev database. The session rolls back."""
    db_session.query(OwnerAssignmentRule).delete()
    db_session.flush()


def _owner(db: Session, name: str) -> Assignee:
    row = Assignee(name=name, email=f"{name}@owner-rule.test", source="manual", is_active=True)
    db.add(row)
    db.flush()
    return row


def test_category_rule_fills_empty_owner_and_does_not_replace_one(db_session: Session):
    accounts = _owner(db_session, "accounts")
    sales = _owner(db_session, "sales")
    db_session.add(
        OwnerAssignmentRule(
            name="Finance → accounts",
            match_category="FINANCE_ACCOUNTS",
            set_owner_id=accounts.id,
            is_active=True,
        )
    )
    db_session.flush()

    unowned = create_business_object(
        db_session,
        object_type=ObjectType.finance_accounts,
        title="Invoice",
        next_action="Pay",
        primary_category="FINANCE_ACCOUNTS",
    )
    hit = apply_owner_assignment_rule(db_session, unowned)
    assert hit is not None
    assert unowned.owner_id == accounts.id
    audited = db_session.query(AuditLog).filter(AuditLog.entity_id == unowned.id, AuditLog.field == "owner_id").all()
    assert audited

    owned = create_business_object(
        db_session,
        object_type=ObjectType.finance_accounts,
        title="Already owned",
        next_action="Pay",
        owner_id=sales.id,
        primary_category="FINANCE_ACCOUNTS",
    )
    assert apply_owner_assignment_rule(db_session, owned) is None
    assert owned.owner_id == sales.id


def test_skips_inactive_assignee_and_uses_the_next_rule(db_session: Session):
    gone = _owner(db_session, "former")
    gone.is_active = False
    accounts = _owner(db_session, "accounts")
    first = datetime(2026, 1, 1, tzinfo=timezone.utc)
    db_session.add_all(
        [
            OwnerAssignmentRule(
                name="Stale",
                match_category="FINANCE_ACCOUNTS",
                set_owner_id=gone.id,
                is_active=True,
                created_at=first,
            ),
            OwnerAssignmentRule(
                name="Current",
                match_category="FINANCE_ACCOUNTS",
                set_owner_id=accounts.id,
                is_active=True,
                created_at=first + timedelta(seconds=1),
            ),
        ]
    )
    db_session.flush()
    hit = match_owner_assignment_rule(db_session, category="finance/accounts")
    assert hit is not None
    assert hit.set_owner_id == accounts.id
    assert match_owner_assignment_rule(db_session, category="IGNORE") is None
    assert match_owner_assignment_rule(db_session, category="UNKNOWN") is None


def test_saving_a_rule_assigns_existing_unowned_only(db_session: Session):
    accounts = _owner(db_session, "accounts")
    sales = _owner(db_session, "sales")
    unowned = create_business_object(
        db_session,
        object_type=ObjectType.finance_accounts,
        title="Open invoice",
        next_action="Pay",
        primary_category="ZZZ_TEST_OWNER_RULE",
    )
    other = create_business_object(
        db_session,
        object_type=ObjectType.rfq,
        title="Quote",
        next_action="Reply",
        primary_category="RFQ",
    )
    owned = create_business_object(
        db_session,
        object_type=ObjectType.finance_accounts,
        title="Already owned",
        next_action="Pay",
        owner_id=sales.id,
        primary_category="ZZZ_TEST_OWNER_RULE",
    )
    rule = OwnerAssignmentRule(
        name="Test category → accounts",
        match_category="ZZZ_TEST_OWNER_RULE",
        set_owner_id=accounts.id,
        is_active=True,
    )
    db_session.add(rule)
    db_session.flush()
    assert assign_unowned_for_rule(db_session, rule) == 1
    db_session.refresh(unowned)
    db_session.refresh(other)
    db_session.refresh(owned)
    assert unowned.owner_id == accounts.id
    assert other.owner_id is None
    assert owned.owner_id == sales.id
    assert assign_unowned_for_rule(db_session, rule) == 0


def test_inactive_rule_and_other_category_do_not_match(db_session: Session):
    accounts = _owner(db_session, "accounts")
    db_session.add(
        OwnerAssignmentRule(
            name="Off",
            match_category="FINANCE_ACCOUNTS",
            set_owner_id=accounts.id,
            is_active=False,
        )
    )
    db_session.flush()
    assert match_owner_assignment_rule(db_session, category="FINANCE_ACCOUNTS") is None
    assert match_owner_assignment_rule(db_session, category="RFQ") is None
