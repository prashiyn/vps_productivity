"""Quoted / estimated value → priority thresholds + write helpers.

Admin-configurable via app_setting key ``value_priority``:
  high_above_inr  — estimated_value > this → high   (default 2 Cr)
  low_below_inr   — estimated_value < this → low    (default 30 L)
  between → medium
  auto_apply_priority — when true, setting value updates priority
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.app_setting import AppSetting
from app.models.business_object import BusinessObject
from app.models.details import RfqDetails
from app.models.enums import ObjectType, Priority, UniversalStatus
from app.services import object_engine

logger = logging.getLogger(__name__)

VALUE_PRIORITY_SETTING_KEY = "value_priority"

# Defaults from product: high > 2 Cr, low < 30 L, else medium
_DEFAULT_HIGH = Decimal("20000000")  # 2 crore
_DEFAULT_LOW = Decimal("3000000")  # 30 lakh


@dataclass(frozen=True)
class ValuePriorityConfig:
    high_above_inr: Decimal = _DEFAULT_HIGH
    low_below_inr: Decimal = _DEFAULT_LOW
    auto_apply_priority: bool = True
    enabled: bool = True

    def clamped(self) -> ValuePriorityConfig:
        high = max(Decimal("0"), self.high_above_inr)
        low = max(Decimal("0"), self.low_below_inr)
        if low > high:
            low, high = high, low
        return ValuePriorityConfig(
            high_above_inr=high,
            low_below_inr=low,
            auto_apply_priority=self.auto_apply_priority,
            enabled=self.enabled,
        )


DEFAULT_VALUE_PRIORITY_CONFIG = ValuePriorityConfig()


def _as_decimal(raw: Any, default: Decimal) -> Decimal:
    try:
        return Decimal(str(raw))
    except Exception:
        return default


def _parse_config(raw: dict[str, Any] | None) -> ValuePriorityConfig:
    if not raw:
        return DEFAULT_VALUE_PRIORITY_CONFIG
    return ValuePriorityConfig(
        high_above_inr=_as_decimal(raw.get("high_above_inr"), _DEFAULT_HIGH),
        low_below_inr=_as_decimal(raw.get("low_below_inr"), _DEFAULT_LOW),
        auto_apply_priority=bool(raw.get("auto_apply_priority", True)),
        enabled=bool(raw.get("enabled", True)),
    ).clamped()


def load_value_priority_config(db: Session) -> ValuePriorityConfig:
    row = db.get(AppSetting, VALUE_PRIORITY_SETTING_KEY)
    return _parse_config(row.value if row else None)


def save_value_priority_config(
    db: Session,
    config: ValuePriorityConfig,
    *,
    updated_by: UUID | None = None,
) -> ValuePriorityConfig:
    cfg = config.clamped()
    payload = {
        "high_above_inr": str(cfg.high_above_inr),
        "low_below_inr": str(cfg.low_below_inr),
        "auto_apply_priority": cfg.auto_apply_priority,
        "enabled": cfg.enabled,
    }
    row = db.get(AppSetting, VALUE_PRIORITY_SETTING_KEY)
    if row is None:
        row = AppSetting(key=VALUE_PRIORITY_SETTING_KEY, value=payload, updated_by=updated_by)
        db.add(row)
    else:
        row.value = payload
        row.updated_by = updated_by
    db.flush()
    return cfg


def priority_for_value(
    amount: Decimal | None,
    config: ValuePriorityConfig | None = None,
) -> Priority | None:
    """Map amount to priority, or None if disabled / no amount."""
    if amount is None:
        return None
    cfg = (config or DEFAULT_VALUE_PRIORITY_CONFIG).clamped()
    if not cfg.enabled:
        return None
    if amount > cfg.high_above_inr:
        return Priority.high
    if amount < cfg.low_below_inr:
        return Priority.low
    return Priority.medium


def set_quoted_value(
    db: Session,
    obj: BusinessObject,
    amount: Decimal,
    *,
    changed_by: UUID | None = None,
    reason: str = "quoted_value",
    apply_priority: bool | None = None,
    config: ValuePriorityConfig | None = None,
) -> dict[str, Any]:
    """Write estimated_value; for RFQ also quotation_value; optionally set priority.

    Blank/skip is the caller's job — this always writes ``amount``.
    """
    cfg = config or load_value_priority_config(db)
    result: dict[str, Any] = {
        "estimated_value": False,
        "quotation_value": False,
        "priority": None,
    }

    old_est = obj.estimated_value
    if old_est is None or Decimal(str(old_est)) != amount:
        object_engine.update_load_bearing_field(
            db,
            obj,
            "estimated_value",
            amount,
            changed_by=changed_by,
            reason=reason,
        )
        result["estimated_value"] = True

    if obj.object_type == ObjectType.rfq:
        details = db.get(RfqDetails, obj.id)
        if details is None:
            details = RfqDetails(object_id=obj.id)
            db.add(details)
            db.flush()
        old_q = details.quotation_value
        if old_q is None or Decimal(str(old_q)) != amount:
            details.quotation_value = amount
            object_engine.write_audit(
                db,
                entity="rfq_details",
                entity_id=obj.id,
                field="quotation_value",
                old=old_q,
                new=amount,
                changed_by=changed_by,
                reason=reason,
            )
            result["quotation_value"] = True

    do_priority = cfg.auto_apply_priority if apply_priority is None else apply_priority
    if do_priority and cfg.enabled:
        pri = priority_for_value(amount, cfg)
        if pri is not None and obj.priority != pri:
            object_engine.change_priority(db, obj, pri, changed_by=changed_by)
            result["priority"] = pri.value

    return result


def rfq_value_by_client(
    db: Session,
    *,
    limit: int = 50,
) -> list[dict[str, Any]]:
    """Open RFQ estimated_value summed per client label (org name or entity_name)."""
    from app.models.identity import Organization

    open_status = BusinessObject.status.notin_(
        [UniversalStatus.completed, UniversalStatus.cancelled]
    )
    org_rows = db.execute(
        select(
            BusinessObject.organization_id,
            Organization.legal_name,
            BusinessObject.entity_name,
            func.coalesce(func.sum(BusinessObject.estimated_value), 0).label("total"),
            func.count(BusinessObject.id).label("rfq_count"),
        )
        .outerjoin(Organization, Organization.id == BusinessObject.organization_id)
        .where(
            BusinessObject.object_type == ObjectType.rfq,
            open_status,
            BusinessObject.estimated_value.isnot(None),
        )
        .group_by(
            BusinessObject.organization_id,
            Organization.legal_name,
            BusinessObject.entity_name,
        )
        .order_by(func.coalesce(func.sum(BusinessObject.estimated_value), 0).desc())
        .limit(limit * 3)  # merge duplicate labels below
    ).all()

    merged: dict[str, dict[str, Any]] = {}
    for organization_id, legal_name, entity_name, total, rfq_count in org_rows:
        label = (legal_name or entity_name or "").strip() or (
            f"org:{organization_id}" if organization_id else "Unknown client"
        )
        key = label.lower()
        if key not in merged:
            merged[key] = {
                "organization_id": str(organization_id) if organization_id else None,
                "client": label,
                "estimated_value_sum": 0.0,
                "rfq_count": 0,
                "currency": "INR",
            }
        merged[key]["estimated_value_sum"] += float(total or 0)
        merged[key]["rfq_count"] += int(rfq_count or 0)
        if organization_id and not merged[key]["organization_id"]:
            merged[key]["organization_id"] = str(organization_id)

    items = sorted(
        merged.values(),
        key=lambda r: r["estimated_value_sum"],
        reverse=True,
    )
    return items[:limit]
