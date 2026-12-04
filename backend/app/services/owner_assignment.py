"""Default owner from classifier label (Admin owner-assignment rules).

The first active rule whose category matches fills ``owner_id`` only when it is
still empty. An owner already set by a person or by a routing rule stays.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.activity import OwnerAssignmentRule
from app.models.assignee import Assignee
from app.models.business_object import BusinessObject
from app.services import object_engine


def _category_key(value: str | None) -> str:
    return (value or "").strip().upper().replace(" ", "_").replace("/", "_")


def match_owner_assignment_rule(
    db: Session,
    *,
    category: str | None,
) -> OwnerAssignmentRule | None:
    cat = _category_key(category)
    if not cat or cat in {"UNKNOWN", "FOLLOW_UP", "IGNORE"}:
        return None
    rules = list(
        db.execute(
            select(OwnerAssignmentRule)
            .where(OwnerAssignmentRule.is_active.is_(True))
            .order_by(OwnerAssignmentRule.created_at.asc())
        )
        .scalars()
        .all()
    )
    for rule in rules:
        if _category_key(rule.match_category) != cat:
            continue
        if rule.set_owner_id is None:
            continue
        assignee = db.get(Assignee, rule.set_owner_id)
        if assignee is None or not assignee.is_active:
            continue
        return rule
    return None


def apply_owner_assignment_rule(
    db: Session,
    obj: BusinessObject,
    *,
    changed_by: uuid.UUID | None = None,
) -> OwnerAssignmentRule | None:
    """Set the accountable owner from the category rule when the object is unowned."""
    if obj.owner_id is not None:
        return None
    rule = match_owner_assignment_rule(db, category=obj.primary_category)
    if rule is None or rule.set_owner_id is None:
        return None
    obj.owner_id = rule.set_owner_id
    _audit_owner(db, obj.id, rule.set_owner_id, changed_by=changed_by)
    return rule


def assign_unowned_for_rule(
    db: Session,
    rule: OwnerAssignmentRule,
    *,
    changed_by: uuid.UUID | None = None,
) -> int:
    """Apply one rule to existing objects that still have no owner.

    Only the winning rule for that category writes. An owner already set stays.
    """
    if not rule.is_active or rule.set_owner_id is None:
        return 0
    winner = match_owner_assignment_rule(db, category=rule.match_category)
    if winner is None or winner.id != rule.id:
        return 0
    cat = _category_key(rule.match_category)
    rows = list(
        db.execute(
            select(BusinessObject).where(
                BusinessObject.owner_id.is_(None),
                BusinessObject.primary_category == cat,
            )
        )
        .scalars()
        .all()
    )
    for obj in rows:
        obj.owner_id = rule.set_owner_id
        _audit_owner(db, obj.id, rule.set_owner_id, changed_by=changed_by)
    if rows:
        db.flush()
    return len(rows)


def apply_active_owner_rules(
    db: Session,
    *,
    changed_by: uuid.UUID | None = None,
) -> int:
    """Apply every active rule, oldest first, to objects that still have no owner."""
    rules = list(
        db.execute(
            select(OwnerAssignmentRule)
            .where(OwnerAssignmentRule.is_active.is_(True))
            .order_by(OwnerAssignmentRule.created_at.asc())
        )
        .scalars()
        .all()
    )
    return sum(assign_unowned_for_rule(db, rule, changed_by=changed_by) for rule in rules)


def _audit_owner(
    db: Session,
    object_id: uuid.UUID,
    owner_id: uuid.UUID,
    *,
    changed_by: uuid.UUID | None,
) -> None:
    object_engine.write_audit(
        db,
        entity="business_object",
        entity_id=object_id,
        field="owner_id",
        old=None,
        new=owner_id,
        changed_by=changed_by,
        reason="owner_assignment_rule",
    )
