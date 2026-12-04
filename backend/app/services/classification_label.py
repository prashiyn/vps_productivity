"""Resolve classifier labels for Work List / Triage.

Prefer denormalized ``business_object.primary_category`` (docs/10 §9). Fall back
to activity.ai_interpretation history. Manual corrections update the denorm
column via manual_classify.

Object tags live primarily on business_object_tag (admin-managed keys). Legacy
follow_up signals on activity.ai_interpretation are still honoured.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.activity import Activity
from app.models.business_object import BusinessObject
from app.services.operator_labels import tags_for_objects


def _category_of(interpretation: dict | None) -> tuple[str | None, str | None]:
    if not isinstance(interpretation, dict):
        return None, None
    classification = interpretation.get("classification") or {}
    category = classification.get("primary_category")
    source = classification.get("source")
    return (str(category) if category else None), (str(source) if source else None)


def classification_categories_for(db: Session, object_ids: list[UUID]) -> dict[UUID, str]:
    """Prefer denormalized business_object.primary_category; fall back to activity history."""
    if not object_ids:
        return {}
    out: dict[UUID, str] = {}
    denorm = db.execute(
        select(BusinessObject.id, BusinessObject.primary_category).where(
            BusinessObject.id.in_(object_ids),
            BusinessObject.primary_category.is_not(None),
        )
    ).all()
    for oid, cat in denorm:
        if cat and cat != "FOLLOW_UP":
            out[oid] = str(cat)

    missing = [oid for oid in object_ids if oid not in out]
    if not missing:
        return out

    rows = db.execute(
        select(Activity.object_id, Activity.ai_interpretation)
        .where(Activity.object_id.in_(missing))
        .where(Activity.ai_interpretation.is_not(None))
        .order_by(Activity.occurred_at.asc())
    ).all()
    first: dict[UUID, str] = {}
    manual: dict[UUID, str] = {}
    for object_id, interpretation in rows:
        category, source = _category_of(interpretation)
        if not category or category == "FOLLOW_UP":
            continue
        first.setdefault(object_id, category)
        if source == "manual":
            manual[object_id] = category
    first.update(manual)
    out.update(first)
    return out


def _legacy_follow_up_flags(db: Session, object_ids: list[UUID]) -> dict[UUID, bool]:
    """Resolve follow_up from activity history (chronological).

    Manual tag replacement (``reason=manual`` + ``tags`` list) and explicit
    ``tag_update.follow_up`` are authoritative — later clears win over older
    classifier/legacy signals so un-tagging Follow-up in the UI sticks.
    """
    if not object_ids:
        return {}
    rows = db.execute(
        select(Activity.object_id, Activity.ai_interpretation)
        .where(Activity.object_id.in_(object_ids))
        .where(Activity.ai_interpretation.is_not(None))
        .order_by(Activity.occurred_at.asc())
    ).all()
    flagged: dict[UUID, bool] = {}
    for object_id, interpretation in rows:
        if not isinstance(interpretation, dict):
            continue
        classification = interpretation.get("classification") or {}
        tags = interpretation.get("tags") or []
        tag_update = interpretation.get("tag_update") or {}

        # Full manual tag set replaces prior follow_up state.
        if interpretation.get("reason") == "manual" and isinstance(tags, list):
            flagged[object_id] = "follow_up" in tags
        elif classification.get("primary_category") == "FOLLOW_UP":
            flagged[object_id] = True
        elif interpretation.get("linked_as") == "follow_up" or classification.get("is_follow_up"):
            flagged[object_id] = True
        elif isinstance(tags, list) and "follow_up" in tags:
            flagged[object_id] = True

        if "follow_up" in tag_update:
            flagged[object_id] = bool(tag_update["follow_up"])
    return flagged


def tags_for(db: Session, object_ids: list[UUID]) -> dict[UUID, list[str]]:
    """Active tag keys per object (table + legacy follow_up activity)."""
    table = tags_for_objects(db, object_ids)
    legacy = _legacy_follow_up_flags(db, object_ids)
    out: dict[UUID, list[str]] = {}
    for oid in object_ids:
        keys = list(table.get(oid) or [])
        # Only surface legacy follow_up when still enabled chronologically.
        if legacy.get(oid) and "follow_up" not in keys:
            keys = [*keys, "follow_up"]
        # stable order: follow_up first if present, then alpha
        keys = sorted(set(keys), key=lambda k: (0 if k == "follow_up" else 1, k))
        out[oid] = keys
    return out


def follow_up_flags_for(db: Session, object_ids: list[UUID]) -> dict[UUID, bool]:
    """FOLLOW_UP is a tag — true when follow_up is present on the object."""
    tagged = tags_for(db, object_ids)
    return {oid: "follow_up" in keys for oid, keys in tagged.items()}
