"""Derive and persist business_object.is_at_risk (docs/05 §10, docs/13).

Rules (Admin-configurable via app_setting key ``at_risk``):
- overdue (due_at < now, open)
- no activity for ``inactivity_days`` on an open object
- waiting (internal or external) longer than ``waiting_external_days``, measured from
  ``waiting_since`` when set, otherwise last activity
- dated follow-up with ``follow_up_at`` in the past
- open VPS commitment with ``due_at`` in the past
- RFQ with non-empty missing_information and due within ``rfq_missing_info_near_days``
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import and_, exists, func, or_, select, update
from sqlalchemy.orm import Session

from app.models.activity import Activity, Commitment
from app.models.app_setting import AppSetting
from app.models.business_object import BusinessObject
from app.models.details import RfqDetails
from app.models.enums import CommitmentParty, ObjectType, UniversalStatus

AT_RISK_SETTING_KEY = "at_risk"

_OPEN = BusinessObject.status.notin_(
    [UniversalStatus.completed, UniversalStatus.cancelled]
)


@dataclass(frozen=True)
class AtRiskConfig:
    inactivity_days: int = 7
    waiting_external_days: int = 5
    rfq_missing_info_near_days: int = 3
    enabled: bool = True

    def clamped(self) -> AtRiskConfig:
        return AtRiskConfig(
            inactivity_days=max(1, min(365, int(self.inactivity_days))),
            waiting_external_days=max(1, min(365, int(self.waiting_external_days))),
            rfq_missing_info_near_days=max(1, min(90, int(self.rfq_missing_info_near_days))),
            enabled=bool(self.enabled),
        )


DEFAULT_AT_RISK_CONFIG = AtRiskConfig()


def _parse_config(raw: dict[str, Any] | None) -> AtRiskConfig:
    data = raw or {}
    try:
        return AtRiskConfig(
            inactivity_days=int(data.get("inactivity_days", DEFAULT_AT_RISK_CONFIG.inactivity_days)),
            waiting_external_days=int(
                data.get("waiting_external_days", DEFAULT_AT_RISK_CONFIG.waiting_external_days)
            ),
            rfq_missing_info_near_days=int(
                data.get(
                    "rfq_missing_info_near_days",
                    DEFAULT_AT_RISK_CONFIG.rfq_missing_info_near_days,
                )
            ),
            enabled=bool(data.get("enabled", True)),
        ).clamped()
    except (TypeError, ValueError):
        return DEFAULT_AT_RISK_CONFIG


def load_at_risk_config(db: Session) -> AtRiskConfig:
    row = db.get(AppSetting, AT_RISK_SETTING_KEY)
    if not row:
        return DEFAULT_AT_RISK_CONFIG
    return _parse_config(row.value if isinstance(row.value, dict) else {})


def save_at_risk_config(
    db: Session,
    config: AtRiskConfig,
    *,
    updated_by: UUID | None = None,
) -> AtRiskConfig:
    cfg = config.clamped()
    row = db.get(AppSetting, AT_RISK_SETTING_KEY)
    payload = asdict(cfg)
    if row is None:
        row = AppSetting(key=AT_RISK_SETTING_KEY, value=payload, updated_by=updated_by)
        db.add(row)
    else:
        row.value = payload
        row.updated_by = updated_by
        row.updated_at = datetime.now(timezone.utc)
    db.flush()
    return cfg


def _last_activity_subq():
    return (
        select(
            Activity.object_id.label("object_id"),
            func.max(Activity.occurred_at).label("last_at"),
        )
        .group_by(Activity.object_id)
        .subquery()
    )


def at_risk_object_ids(
    db: Session,
    *,
    now: datetime | None = None,
    config: AtRiskConfig | None = None,
) -> set[UUID]:
    """Ids that should have is_at_risk=true under current rules."""
    cfg = (config or load_at_risk_config(db)).clamped()
    if not cfg.enabled:
        return set()
    now = now or datetime.now(timezone.utc)
    last = _last_activity_subq()
    # Fallback when no activities: object.created_at
    last_touch = func.coalesce(last.c.last_at, BusinessObject.created_at)

    inactivity_cut = now - timedelta(days=cfg.inactivity_days)
    waiting_cut = now - timedelta(days=cfg.waiting_external_days)
    near_end = now + timedelta(days=cfg.rfq_missing_info_near_days)

    overdue = and_(_OPEN, BusinessObject.due_at.is_not(None), BusinessObject.due_at < now)
    inactive = and_(_OPEN, last_touch < inactivity_cut)
    waiting_anchor = func.coalesce(BusinessObject.waiting_since, last_touch)
    waiting_long = and_(
        BusinessObject.status.in_(
            [UniversalStatus.waiting_external, UniversalStatus.waiting_internal]
        ),
        waiting_anchor < waiting_cut,
    )
    follow_up_overdue = and_(
        _OPEN,
        BusinessObject.follow_up_at.is_not(None),
        BusinessObject.follow_up_at < now,
    )
    vps_overdue = exists(
        select(Commitment.id).where(
            Commitment.object_id == BusinessObject.id,
            Commitment.party == CommitmentParty.vps,
            Commitment.status == "open",
            Commitment.due_at.is_not(None),
            Commitment.due_at < now,
        )
    )
    # Non-empty JSON array on rfq_details.missing_information
    missing_nonempty = and_(
        RfqDetails.missing_information.is_not(None),
        func.jsonb_typeof(RfqDetails.missing_information) == "array",
        func.jsonb_array_length(RfqDetails.missing_information) > 0,
    )
    rfq_due = func.coalesce(BusinessObject.due_at, RfqDetails.quotation_deadline)
    rfq_missing_near = and_(
        _OPEN,
        BusinessObject.object_type == ObjectType.rfq,
        missing_nonempty,
        rfq_due.is_not(None),
        rfq_due >= now,
        rfq_due < near_end,
    )

    q = (
        select(BusinessObject.id)
        .outerjoin(last, last.c.object_id == BusinessObject.id)
        .outerjoin(RfqDetails, RfqDetails.object_id == BusinessObject.id)
        .where(or_(overdue, inactive, waiting_long, rfq_missing_near, follow_up_overdue, vps_overdue))
    )
    return set(db.execute(q).scalars().all())


def refresh_at_risk_flags(
    db: Session,
    *,
    now: datetime | None = None,
    config: AtRiskConfig | None = None,
) -> dict[str, Any]:
    """Recompute is_at_risk for all objects. Returns summary counts."""
    cfg = (config or load_at_risk_config(db)).clamped()
    now = now or datetime.now(timezone.utc)
    if not cfg.enabled:
        cleared = db.execute(
            update(BusinessObject)
            .where(BusinessObject.is_at_risk.is_(True))
            .values(is_at_risk=False)
        ).rowcount
        db.flush()
        return {
            "enabled": False,
            "at_risk": 0,
            "cleared": int(cleared or 0),
            "config": asdict(cfg),
        }

    risk_ids = at_risk_object_ids(db, now=now, config=cfg)
    # Clear flags that no longer apply
    if risk_ids:
        cleared = db.execute(
            update(BusinessObject)
            .where(
                BusinessObject.is_at_risk.is_(True),
                BusinessObject.id.notin_(list(risk_ids)),
            )
            .values(is_at_risk=False)
        ).rowcount
        set_true = db.execute(
            update(BusinessObject)
            .where(
                BusinessObject.id.in_(list(risk_ids)),
                BusinessObject.is_at_risk.is_(False),
            )
            .values(is_at_risk=True)
        ).rowcount
    else:
        cleared = db.execute(
            update(BusinessObject)
            .where(BusinessObject.is_at_risk.is_(True))
            .values(is_at_risk=False)
        ).rowcount
        set_true = 0
    db.flush()
    return {
        "enabled": True,
        "at_risk": len(risk_ids),
        "marked": int(set_true or 0),
        "cleared": int(cleared or 0),
        "config": asdict(cfg),
        "as_of": now.isoformat(),
    }
