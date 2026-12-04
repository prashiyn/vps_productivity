"""Category-first identity: denorm labels, actionable PO/Finance, code prefixes."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.activity import Activity
from app.models.business_object import BusinessObject
from app.models.enums import ActivityType, ObjectType, SourceType, UniversalStatus
from app.schemas.ai_contracts import ACTIONABLE_CATEGORIES
from app.services.acceptance import ACTIONABLE_TYPES, criterion_ownership
from app.services.classification_label import classification_categories_for
from app.services.object_engine import create_business_object
from app.services.work_views import CONTROL_TOWER_FILTERS


def test_actionable_categories_include_po_finance():
    assert "PURCHASE_ORDER" in ACTIONABLE_CATEGORIES
    assert "INVOICE" in ACTIONABLE_CATEGORIES
    assert "FINANCE_ACCOUNTS" in ACTIONABLE_CATEGORIES
    assert ObjectType.information not in ACTIONABLE_TYPES


def test_unowned_includes_purchase_order_category(db_session: Session):
    info = create_business_object(
        db_session,
        object_type=ObjectType.information,
        title="Generic info unowned",
        owner_id=None,
        primary_category="INFORMATION",
    )
    po = create_business_object(
        db_session,
        object_type=ObjectType.purchase_order,
        title="PO unowned",
        owner_id=None,
        primary_category="PURCHASE_ORDER",
        summary_family="purchase_order",
    )
    db_session.flush()
    now = datetime.now(timezone.utc)
    clause = CONTROL_TOWER_FILTERS["unowned"](now)
    rows = list(db_session.execute(select(BusinessObject).where(clause)).scalars().all())
    ids = {r.id for r in rows}
    assert po.id in ids
    # Plain INFORMATION (engine + category) remains non-actionable for Unowned.
    assert info.id not in ids


def test_classification_categories_prefer_denorm(db_session: Session):
    obj = create_business_object(
        db_session,
        object_type=ObjectType.finance_accounts,
        title="Invoice thread",
        primary_category="INVOICE",
        summary_family="finance_accounts",
    )
    db_session.flush()
    # Stale activity says something else — denorm wins.
    db_session.add(
        Activity(
            object_id=obj.id,
            activity_type=ActivityType.email_received,
            source_type_val=SourceType.gmail,
            ai_interpretation={
                "classification": {"primary_category": "INFORMATION", "confidence": 0.5}
            },
        )
    )
    db_session.flush()
    cats = classification_categories_for(db_session, [obj.id])
    assert cats[obj.id] == "INVOICE"


def test_ownership_counts_po_as_actionable_unowned(db_session: Session):
    create_business_object(
        db_session,
        object_type=ObjectType.purchase_order,
        title="PO needs owner",
        owner_id=None,
        primary_category="PURCHASE_ORDER",
        status=UniversalStatus.new,
    )
    db_session.flush()
    own = criterion_ownership(db_session)
    assert own.detail["unowned_queue"] >= 1
