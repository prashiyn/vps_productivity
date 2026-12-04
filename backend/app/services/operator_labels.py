"""CRUD helpers for admin-managed operator labels (categories + tags)."""

from __future__ import annotations

import re
import uuid
from typing import Any

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.operator_label import BusinessObjectTag, OperatorLabel
from app.models.enums import ObjectType

_KEY_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,63}$")
VALID_KINDS = frozenset({"category", "tag"})
VALID_OBJECT_TYPES = frozenset(t.value for t in ObjectType)


def normalize_key(raw: str, *, kind: str) -> str:
    text = (raw or "").strip().replace(" ", "_").replace("-", "_").replace("/", "_")
    if kind == "category":
        text = text.upper()
    else:
        text = text.lower()
    if not _KEY_RE.match(text):
        raise HTTPException(400, "key must start with a letter and use letters, digits, underscore")
    return text


def list_labels(
    db: Session,
    *,
    kind: str | None = None,
    include_inactive: bool = False,
) -> list[OperatorLabel]:
    q = select(OperatorLabel).order_by(OperatorLabel.kind, OperatorLabel.sort_order, OperatorLabel.label)
    if kind:
        if kind not in VALID_KINDS:
            raise HTTPException(400, "kind must be category or tag")
        q = q.where(OperatorLabel.kind == kind)
    if not include_inactive:
        q = q.where(OperatorLabel.is_active.is_(True))
    return list(db.execute(q).scalars().all())


def active_category_labels(db: Session) -> list[OperatorLabel]:
    return list_labels(db, kind="category", include_inactive=False)


def active_tag_labels(db: Session) -> list[OperatorLabel]:
    return list_labels(db, kind="tag", include_inactive=False)


def get_category_by_key(db: Session, key: str) -> OperatorLabel | None:
    normalized = key.strip().upper().replace(" ", "_")
    return db.execute(
        select(OperatorLabel).where(
            OperatorLabel.kind == "category",
            OperatorLabel.key == normalized,
            OperatorLabel.is_active.is_(True),
        )
    ).scalar_one_or_none()


def create_label(
    db: Session,
    *,
    kind: str,
    key: str,
    label: str,
    config: dict[str, Any] | None = None,
    sort_order: int = 0,
    is_active: bool = True,
) -> OperatorLabel:
    if kind not in VALID_KINDS:
        raise HTTPException(400, "kind must be category or tag")
    key_n = normalize_key(key, kind=kind)
    label_n = (label or "").strip() or key_n.replace("_", " ").title()
    cfg = _normalize_config(kind, config or {})
    existing = db.execute(
        select(OperatorLabel).where(OperatorLabel.kind == kind, OperatorLabel.key == key_n)
    ).scalar_one_or_none()
    if existing:
        existing.label = label_n
        existing.is_active = is_active
        existing.sort_order = sort_order
        existing.config = cfg
        db.flush()
        return existing
    row = OperatorLabel(
        kind=kind,
        key=key_n,
        label=label_n,
        is_active=is_active,
        sort_order=sort_order,
        config=cfg,
    )
    db.add(row)
    db.flush()
    return row


def update_label(
    db: Session,
    row: OperatorLabel,
    *,
    key: str | None = None,
    label: str | None = None,
    is_active: bool | None = None,
    sort_order: int | None = None,
    config: dict[str, Any] | None = None,
) -> OperatorLabel:
    if key is not None:
        key_n = normalize_key(key, kind=row.kind)
        if key_n != row.key:
            clash = db.execute(
                select(OperatorLabel).where(
                    OperatorLabel.kind == row.kind,
                    OperatorLabel.key == key_n,
                    OperatorLabel.id != row.id,
                )
            ).scalar_one_or_none()
            if clash:
                raise HTTPException(400, f"A {row.kind} with key {key_n!r} already exists")
            row.key = key_n
    if label is not None:
        row.label = label.strip() or row.label
    if is_active is not None:
        row.is_active = is_active
    if sort_order is not None:
        row.sort_order = sort_order
    if config is not None:
        row.config = _normalize_config(row.kind, config)
    db.flush()
    return row


def _normalize_config(kind: str, config: dict[str, Any]) -> dict[str, Any]:
    if kind == "tag":
        return {}
    ignore = bool(config.get("ignore"))
    object_type = str(config.get("object_type") or "information").strip().lower()
    if object_type not in VALID_OBJECT_TYPES:
        raise HTTPException(400, f"Invalid object_type: {object_type}")
    return {"object_type": object_type, "ignore": ignore}


def set_object_tags(
    db: Session,
    object_id: uuid.UUID,
    tag_keys: list[str],
    *,
    changed_by: uuid.UUID | None,
) -> list[str]:
    """Replace the object's tags with the given active tag keys. Returns sorted keys."""
    wanted_keys = sorted({normalize_key(k, kind="tag") for k in tag_keys if k and k.strip()})
    if wanted_keys:
        rows = list(
            db.execute(
                select(OperatorLabel).where(
                    OperatorLabel.kind == "tag",
                    OperatorLabel.key.in_(wanted_keys),
                    OperatorLabel.is_active.is_(True),
                )
            ).scalars()
        )
        found = {r.key: r for r in rows}
        missing = [k for k in wanted_keys if k not in found]
        if missing:
            raise HTTPException(400, f"Unknown or inactive tags: {', '.join(missing)}")
    else:
        found = {}

    existing = list(
        db.execute(select(BusinessObjectTag).where(BusinessObjectTag.object_id == object_id)).scalars()
    )
    existing_by_tag = {e.tag_id: e for e in existing}
    wanted_ids = {found[k].id for k in wanted_keys}

    for tag_id, link in list(existing_by_tag.items()):
        if tag_id not in wanted_ids:
            db.delete(link)

    for key in wanted_keys:
        tag = found[key]
        if tag.id not in existing_by_tag:
            db.add(
                BusinessObjectTag(
                    object_id=object_id,
                    tag_id=tag.id,
                    created_by=changed_by,
                )
            )
    db.flush()
    return wanted_keys


def tags_for_objects(db: Session, object_ids: list[uuid.UUID]) -> dict[uuid.UUID, list[str]]:
    if not object_ids:
        return {}
    rows = db.execute(
        select(BusinessObjectTag.object_id, OperatorLabel.key)
        .join(OperatorLabel, OperatorLabel.id == BusinessObjectTag.tag_id)
        .where(BusinessObjectTag.object_id.in_(object_ids))
        .where(OperatorLabel.kind == "tag")
        .order_by(OperatorLabel.sort_order, OperatorLabel.key)
    ).all()
    out: dict[uuid.UUID, list[str]] = {oid: [] for oid in object_ids}
    for oid, key in rows:
        out.setdefault(oid, []).append(key)
    return out
