"""Read the docs/06 classification label stored on activities.

object_type stays the MVP engine type. The finer CLASSIFICATION_CATEGORIES label
lives in activity.ai_interpretation. A later manual correction (source=manual)
overrides the original model label.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.activity import Activity


def _category_of(interpretation: dict | None) -> tuple[str | None, str | None]:
    if not isinstance(interpretation, dict):
        return None, None
    classification = interpretation.get("classification") or {}
    category = classification.get("primary_category")
    source = classification.get("source")
    return (str(category) if category else None), (str(source) if source else None)


def classification_categories_for(db: Session, object_ids: list[UUID]) -> dict[UUID, str]:
    if not object_ids:
        return {}
    rows = db.execute(
        select(Activity.object_id, Activity.ai_interpretation)
        .where(Activity.object_id.in_(object_ids))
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
    return first


def follow_up_flags_for(db: Session, object_ids: list[UUID]) -> dict[UUID, bool]:
    """FOLLOW_UP is a tag, including legacy classifications stored as a category."""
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
        if classification.get("primary_category") == "FOLLOW_UP":
            flagged[object_id] = True
        if interpretation.get("linked_as") == "follow_up" or classification.get("is_follow_up"):
            flagged[object_id] = True
        if isinstance(tags, list) and "follow_up" in tags:
            flagged[object_id] = True
        if "follow_up" in tag_update:
            flagged[object_id] = bool(tag_update["follow_up"])
    return flagged
