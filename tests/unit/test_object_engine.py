"""Unit tests for object engine + RBAC (SQLite-friendly where possible; skip if no Postgres)."""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import CurrentUser, UserRole
from app.models.activity import AuditLog
from app.models.assignee import Assignee
from app.models.enums import ObjectType, UniversalStatus
from app.models.identity import AppUser
from app.services.object_engine import change_owner, code_prefix_for, create_business_object
from app.services.rbac import visibility_scope

_TEST_EMAIL_DOMAIN = "wct-test.invalid"


def test_visibility_scope_manager():
    user = CurrentUser(id=uuid.uuid4(), email="m@x.com", full_name="M", role=UserRole.manager)
    assert visibility_scope(user)["scope"] == "all"


def test_visibility_scope_member():
    uid = uuid.uuid4()
    user = CurrentUser(id=uid, email="u@x.com", full_name="U", role=UserRole.member)
    scope = visibility_scope(user)
    # Small-team operators: ownership is accountability, not visibility.
    assert scope["scope"] == "all"


def test_category_code_prefixes():
    assert code_prefix_for(ObjectType.purchase_order, primary_category="PURCHASE_ORDER") == "PO"
    assert code_prefix_for(ObjectType.finance_accounts, primary_category="INVOICE") == "INV"
    assert code_prefix_for(ObjectType.finance_accounts, primary_category="FINANCE_ACCOUNTS") == "FIN"
    assert code_prefix_for(ObjectType.purchase) == "PUR"
    assert code_prefix_for(ObjectType.engineering) == "ENG"
    assert code_prefix_for(ObjectType.information, primary_category="INFORMATION") == "INF"
    assert code_prefix_for(ObjectType.rfq) == "RFQ"


def test_create_purchase_order_uses_po_code(db_session: Session):
    obj = create_business_object(
        db_session,
        object_type=ObjectType.purchase_order,
        title="PO for Hinges",
        primary_category="PURCHASE_ORDER",
        summary_family="purchase_order",
    )
    db_session.flush()
    assert obj.code.startswith("PO-")
    assert obj.object_type == ObjectType.purchase_order
    assert obj.primary_category == "PURCHASE_ORDER"
    assert obj.summary_family == "purchase_order"
    assert "Acknowledge PO" in (obj.next_action or "")


def test_po_code_unique_with_and_without_primary_category(db_session: Session):
    """Needs-Review create (type only) must not reuse AI PO-YYYY-NNNN codes."""
    from app.models.activity import ObjectCodeSequence
    from app.services.object_engine import next_object_code
    from sqlalchemy import select

    a = create_business_object(
        db_session,
        object_type=ObjectType.purchase_order,
        title="AI PO",
        primary_category="PURCHASE_ORDER",
    )
    db_session.flush()
    b = create_business_object(
        db_session,
        object_type=ObjectType.purchase_order,
        title="Manual PO without category at create",
    )
    db_session.flush()
    assert a.code != b.code
    assert a.code.startswith("PO-")
    assert b.code.startswith("PO-")
    # Sequence continues past both
    c = next_object_code(
        db_session, ObjectType.purchase_order, primary_category="PURCHASE_ORDER"
    )
    assert c != a.code and c != b.code

    # Stale counter (behind MAX existing) must catch up — the UniqueViolation root cause.
    year = int(a.code.split("-")[1])
    seq = db_session.execute(
        select(ObjectCodeSequence).where(
            ObjectCodeSequence.object_type == "prefix:PO",
            ObjectCodeSequence.year == year,
        )
    ).scalar_one()
    seq.last_value = 0
    db_session.flush()
    recovered = next_object_code(db_session, ObjectType.purchase_order)
    assert int(recovered.split("-")[-1]) > max(
        int(a.code.split("-")[-1]), int(b.code.split("-")[-1])
    )


def test_create_rfq_and_owner_change_writes_audit(db_session: Session):
    user = AppUser(
        email=f"owner-{uuid.uuid4()}@{_TEST_EMAIL_DOMAIN}",
        full_name="Owner",
        role="member",
    )
    db_session.add(user)
    db_session.flush()

    obj = create_business_object(
        db_session,
        object_type=ObjectType.rfq,
        title="Test RFQ cleaning system",
        next_action="Prepare quotation",
        created_by=user.id,
    )
    db_session.flush()
    assert obj.code.startswith("RFQ-")
    assert obj.status == UniversalStatus.new

    other = Assignee(
        name="Other",
        email=f"other-{uuid.uuid4()}@{_TEST_EMAIL_DOMAIN}",
        source="manual",
        is_active=True,
    )
    db_session.add(other)
    db_session.flush()

    change_owner(db_session, obj, other.id, changed_by=user.id)
    db_session.flush()

    assert obj.status == UniversalStatus.assigned

    audits = db_session.execute(
        select(AuditLog).where(AuditLog.entity_id == obj.id, AuditLog.field == "owner_id")
    ).scalars().all()
    assert len(audits) >= 1
    assert audits[-1].new_value["value"] == str(other.id)

    status_audits = db_session.execute(
        select(AuditLog).where(
            AuditLog.entity_id == obj.id,
            AuditLog.field == "status",
            AuditLog.reason == "owner_assigned",
        )
    ).scalars().all()
    assert len(status_audits) >= 1


def test_assign_owner_promotes_triage_to_assigned(db_session: Session):
    user = AppUser(
        email=f"owner-{uuid.uuid4()}@{_TEST_EMAIL_DOMAIN}",
        full_name="Owner",
        role="member",
    )
    db_session.add(user)
    db_session.flush()
    obj = create_business_object(
        db_session,
        object_type=ObjectType.rfq,
        title="Triage item",
        status=UniversalStatus.triage,
        created_by=user.id,
    )
    db_session.flush()
    assignee = Assignee(
        name="A",
        email=f"a-{uuid.uuid4()}@{_TEST_EMAIL_DOMAIN}",
        source="manual",
        is_active=True,
    )
    db_session.add(assignee)
    db_session.flush()

    change_owner(db_session, obj, assignee.id, changed_by=user.id)
    db_session.flush()
    assert obj.status == UniversalStatus.assigned
