"""Value → priority thresholds and quoted_value write path."""

from __future__ import annotations

from decimal import Decimal

from sqlalchemy.orm import Session

from app.models.enums import ObjectType, Priority
from app.services.object_engine import create_business_object
from app.services.value_priority import (
    ValuePriorityConfig,
    load_value_priority_config,
    priority_for_value,
    save_value_priority_config,
    set_quoted_value,
)


def test_priority_for_value_defaults():
    assert priority_for_value(Decimal("25000000")) == Priority.high  # > 2 Cr
    assert priority_for_value(Decimal("20000000")) == Priority.medium  # not >
    assert priority_for_value(Decimal("5000000")) == Priority.medium
    assert priority_for_value(Decimal("2999999")) == Priority.low  # < 30 L
    assert priority_for_value(None) is None


def test_set_quoted_value_rfq_and_priority(db_session: Session):
    obj = create_business_object(
        db_session,
        object_type=ObjectType.rfq,
        title="Big quote",
        next_action="Send",
    )
    db_session.flush()
    save_value_priority_config(
        db_session,
        ValuePriorityConfig(
            high_above_inr=Decimal("20000000"),
            low_below_inr=Decimal("3000000"),
            auto_apply_priority=True,
            enabled=True,
        ),
    )
    result = set_quoted_value(
        db_session,
        obj,
        Decimal("28000000"),
        changed_by=None,
        reason="test",
    )
    db_session.flush()
    db_session.refresh(obj)
    assert result["estimated_value"] is True
    assert result["quotation_value"] is True
    assert result["priority"] == "high"
    assert float(obj.estimated_value) == 28_000_000
    assert obj.priority == Priority.high

    from app.models.details import RfqDetails

    details = db_session.get(RfqDetails, obj.id)
    assert details is not None
    assert float(details.quotation_value) == 28_000_000


def test_set_quoted_value_non_rfq_no_quotation_row(db_session: Session):
    obj = create_business_object(
        db_session,
        object_type=ObjectType.service_request,
        title="Spare parts",
        next_action="Order",
    )
    db_session.flush()
    set_quoted_value(db_session, obj, Decimal("500000"), reason="test")
    db_session.flush()
    db_session.refresh(obj)
    assert float(obj.estimated_value) == 500_000
    assert obj.priority == Priority.low

    from app.models.details import RfqDetails

    assert db_session.get(RfqDetails, obj.id) is None


def test_save_load_config(db_session: Session):
    save_value_priority_config(
        db_session,
        ValuePriorityConfig(
            high_above_inr=Decimal("10000000"),
            low_below_inr=Decimal("1000000"),
            auto_apply_priority=False,
            enabled=True,
        ),
        updated_by=None,
    )
    cfg = load_value_priority_config(db_session)
    assert cfg.high_above_inr == Decimal("10000000")
    assert cfg.low_below_inr == Decimal("1000000")
    assert cfg.auto_apply_priority is False
