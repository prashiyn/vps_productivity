"""Pure helpers for My Work buckets and Control Tower / Work List presets.

Control Tower counts and Work List ``preset=`` filters share the same clause
builders so every CT tile reconciles with the list it opens (docs/02 Screen 5).
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Callable

from sqlalchemy import ColumnElement, or_
from sqlalchemy.sql import Select

from app.models.business_object import BusinessObject
from app.models.enums import ObjectType, Priority, UniversalStatus
from app.schemas.ai_contracts import ACTIONABLE_CATEGORIES

# Actionable types for Unowned (aligned with acceptance.ACTIONABLE_TYPES).
_ACTIONABLE = (
    ObjectType.rfq,
    ObjectType.service_request,
    ObjectType.supplier_quote,
    ObjectType.meeting,
    ObjectType.event,
    ObjectType.task,
    ObjectType.purchase_order,
    ObjectType.purchase,
    ObjectType.finance_accounts,
    ObjectType.engineering,
)

_OPEN = BusinessObject.status.notin_(
    [UniversalStatus.completed, UniversalStatus.cancelled]
)
_NEWISH = BusinessObject.status.in_([UniversalStatus.new, UniversalStatus.triage])


def day_bounds(now: datetime) -> tuple[datetime, datetime, datetime]:
    start_today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    end_today = start_today + timedelta(days=1)
    end_week = start_today + timedelta(days=7)
    return start_today, end_today, end_week


def _overdue(now: datetime) -> ColumnElement[bool]:
    return (BusinessObject.due_at < now) & _OPEN


def _due_today(now: datetime) -> ColumnElement[bool]:
    start, end_today, _ = day_bounds(now)
    return (
        (BusinessObject.due_at >= start)
        & (BusinessObject.due_at < end_today)
        & _OPEN
    )


def _due_this_week(now: datetime) -> ColumnElement[bool]:
    start, _, end_week = day_bounds(now)
    return (BusinessObject.due_at >= start) & (BusinessObject.due_at < end_week) & _OPEN


def _new_rfqs(_now: datetime) -> ColumnElement[bool]:
    return (BusinessObject.object_type == ObjectType.rfq) & _NEWISH


def _new_service(_now: datetime) -> ColumnElement[bool]:
    return (BusinessObject.object_type == ObjectType.service_request) & _NEWISH


def _new_supplier(_now: datetime) -> ColumnElement[bool]:
    return (BusinessObject.object_type == ObjectType.supplier_quote) & _NEWISH


def _waiting_external(_now: datetime) -> ColumnElement[bool]:
    return BusinessObject.status == UniversalStatus.waiting_external


def _waiting_internal(_now: datetime) -> ColumnElement[bool]:
    return BusinessObject.status == UniversalStatus.waiting_internal


def _waiting_supplier(_now: datetime) -> ColumnElement[bool]:
    return (BusinessObject.object_type == ObjectType.supplier_quote) & BusinessObject.status.in_(
        [UniversalStatus.waiting_external, UniversalStatus.waiting_internal]
    )


def _unowned(_now: datetime) -> ColumnElement[bool]:
    return (
        BusinessObject.owner_id.is_(None)
        & _OPEN
        & or_(
            BusinessObject.object_type.in_(_ACTIONABLE),
            BusinessObject.primary_category.in_(list(ACTIONABLE_CATEGORIES)),
        )
    )


def _at_risk(_now: datetime) -> ColumnElement[bool]:
    return BusinessObject.is_at_risk.is_(True) & _OPEN


def _meetings_today(now: datetime) -> ColumnElement[bool]:
    start, end_today, _ = day_bounds(now)
    return (
        (BusinessObject.object_type == ObjectType.meeting)
        & (BusinessObject.due_at >= start)
        & (BusinessObject.due_at < end_today)
        & _OPEN
    )


def _meetings_this_week(now: datetime) -> ColumnElement[bool]:
    start, _, end_week = day_bounds(now)
    return (
        (BusinessObject.object_type == ObjectType.meeting)
        & (BusinessObject.due_at >= start)
        & (BusinessObject.due_at < end_week)
        & _OPEN
    )


def _rfq_open(_now: datetime) -> ColumnElement[bool]:
    return (BusinessObject.object_type == ObjectType.rfq) & _OPEN


def _rfq_awaiting_response(_now: datetime) -> ColumnElement[bool]:
    return (BusinessObject.object_type == ObjectType.rfq) & (
        BusinessObject.status == UniversalStatus.waiting_external
    )


def _rfq_overdue(now: datetime) -> ColumnElement[bool]:
    return (BusinessObject.object_type == ObjectType.rfq) & _overdue(now)


def _service_open(_now: datetime) -> ColumnElement[bool]:
    return (BusinessObject.object_type == ObjectType.service_request) & _OPEN


def _service_critical(_now: datetime) -> ColumnElement[bool]:
    return (
        (BusinessObject.object_type == ObjectType.service_request)
        & (BusinessObject.priority == Priority.critical)
        & _OPEN
    )


def _service_overdue(now: datetime) -> ColumnElement[bool]:
    return (BusinessObject.object_type == ObjectType.service_request) & _overdue(now)


def _supplier_pending(_now: datetime) -> ColumnElement[bool]:
    return (BusinessObject.object_type == ObjectType.supplier_quote) & _OPEN


def _supplier_overdue(now: datetime) -> ColumnElement[bool]:
    return (BusinessObject.object_type == ObjectType.supplier_quote) & _overdue(now)


# Metric key → SQL clause builder. Preset id on /work is the same string.
CONTROL_TOWER_FILTERS: dict[str, Callable[[datetime], ColumnElement[bool]]] = {
    "overdue": _overdue,
    "due_today": _due_today,
    "due_this_week": _due_this_week,
    "new_rfqs": _new_rfqs,
    "new_service": _new_service,
    "new_supplier": _new_supplier,
    "waiting_external": _waiting_external,
    "waiting_internal": _waiting_internal,
    "waiting_supplier": _waiting_supplier,
    "unowned": _unowned,
    "at_risk": _at_risk,
    "meetings_today": _meetings_today,
    "meetings_this_week": _meetings_this_week,
    "rfq_open": _rfq_open,
    "rfq_awaiting_response": _rfq_awaiting_response,
    "rfq_overdue": _rfq_overdue,
    "service_open": _service_open,
    "service_critical": _service_critical,
    "service_overdue": _service_overdue,
    "supplier_pending": _supplier_pending,
    "supplier_overdue": _supplier_overdue,
}

# Control Tower metric → Work List preset (1:1 — count must equal list).
CONTROL_TOWER_PRESET_LINKS: dict[str, str] = {k: k for k in CONTROL_TOWER_FILTERS}

# Presets that also appear as Work List chips (derived / CT drill-downs).
DERIVED_WORK_PRESETS: frozenset[str] = frozenset(CONTROL_TOWER_FILTERS.keys()) | frozenset(
    {"cancelled", "unclassified"}
)


def apply_derived_preset(query: Select, preset: str, now: datetime) -> Select | None:
    """Apply a shared CT/derived Work List preset. Returns None if unknown."""
    builder = CONTROL_TOWER_FILTERS.get(preset)
    if builder is None:
        return None
    return query.where(builder(now))


def bucket_my_work_rows(rows: list[Any], now: datetime) -> dict[str, list[Any]]:
    """Split owned/next-action rows into overdue/today/this_week/waiting/new."""
    start_today, end_today, end_week = day_bounds(now)
    overdue: list[Any] = []
    today: list[Any] = []
    this_week: list[Any] = []
    waiting: list[Any] = []
    new: list[Any] = []
    for r in rows:
        due = getattr(r, "due_at", None)
        status = getattr(r, "status", None)
        if due and due < now:
            overdue.append(r)
        elif due and start_today <= due < end_today:
            today.append(r)
        elif due and due < end_week:
            this_week.append(r)
        if status in (UniversalStatus.waiting_external, UniversalStatus.waiting_internal):
            waiting.append(r)
        if status in (UniversalStatus.new, UniversalStatus.assigned, UniversalStatus.triage):
            new.append(r)
    return {
        "overdue": overdue,
        "today": today,
        "this_week": this_week,
        "waiting": waiting,
        "new": new,
    }
