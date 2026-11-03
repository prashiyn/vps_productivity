"""Realign business_object.object_type from denormalized primary_category.

Uses CATEGORY_TO_OBJECT_TYPE (ai_contracts). Does not call the LLM — safe for
bulk repair after mapping changes. Ensures type-specific details rows exist.
"""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.models.activity import RawEmail
from app.models.business_object import BusinessObject
from app.models.enums import ObjectType, UniversalStatus
from app.schemas.ai_contracts import CATEGORY_TO_OBJECT_TYPE
from app.services.object_engine import DETAILS_CLS, write_audit


_OPEN = BusinessObject.status.notin_(
    [UniversalStatus.completed, UniversalStatus.cancelled]
)

# Clear PO signals in subject (case-insensitive). Avoids bare "POST"/"POWER".
_PO_SUBJECT = re.compile(
    r"(?i)(?:\bpurchase\s+orders?\b|\bp\.?\s*o\.?\b\s*#?\s*\d|\bpo\s*[#:\-]?\s*\d|"
    r"^(?:fwd:\s*|re:\s*|fw:\s*)*po\b|\bpo\s+for\b|\bpo\s+no\b|\bpo\s+number\b)"
)


def expected_object_type(primary_category: str | None) -> ObjectType | None:
    cat = (primary_category or "").strip().upper().replace(" ", "_")
    mapped = CATEGORY_TO_OBJECT_TYPE.get(cat)
    if not mapped:
        return None
    try:
        return ObjectType(mapped)
    except ValueError:
        return None


def realign_object_types(
    db: Session,
    *,
    dry_run: bool = True,
    limit: int | None = None,
    object_ids: list | None = None,
) -> dict[str, Any]:
    """Fix engine type when primary_category maps to a different ObjectType."""
    q = select(BusinessObject).where(_OPEN, BusinessObject.primary_category.is_not(None))
    if object_ids is not None:
        q = q.where(BusinessObject.id.in_(object_ids))
    q = q.order_by(BusinessObject.updated_at.desc().nullslast())
    if limit is not None:
        q = q.limit(limit)

    rows = list(db.execute(q).scalars().all())
    changed: list[dict[str, str]] = []
    skipped = 0
    for obj in rows:
        want = expected_object_type(obj.primary_category)
        if want is None or obj.object_type == want:
            skipped += 1
            continue
        changed.append(
            {
                "code": obj.code,
                "category": obj.primary_category or "",
                "from": obj.object_type.value,
                "to": want.value,
            }
        )
        if dry_run:
            continue
        previous = obj.object_type
        details_cls = DETAILS_CLS[want]
        if db.get(details_cls, obj.id) is None:
            db.add(details_cls(object_id=obj.id))
        obj.object_type = want
        write_audit(
            db,
            entity="business_object",
            entity_id=obj.id,
            field="object_type",
            old=previous.value,
            new=want.value,
            reason="realign_category_map",
        )
    if not dry_run and changed:
        db.commit()
    return {
        "dry_run": dry_run,
        "scanned": len(rows),
        "changed": len(changed),
        "skipped": skipped,
        "samples": changed[:50],
    }


def realign_po_subjects(
    db: Session,
    *,
    dry_run: bool = True,
    object_ids: list | None = None,
) -> dict[str, Any]:
    """Promote clear PO-subject Suggested rows to PURCHASE_ORDER / purchase_order.

    LLM sometimes labels these INFORMATION / PURCHASE / COMMERCIAL. Subject
    heuristics fix the common miss without waiting on reclassify.
    """
    q = (
        select(BusinessObject)
        .join(RawEmail, RawEmail.object_id == BusinessObject.id)
        .where(
            _OPEN,
            RawEmail.processing_state.notin_(["ignored"]),
            or_(
                RawEmail.subject.ilike("%purchase order%"),
                RawEmail.subject.ilike("%PO %"),
                RawEmail.subject.ilike("PO%"),
                RawEmail.subject.ilike("% PO%"),
                RawEmail.subject.ilike("%P.O.%"),
            ),
        )
        .distinct()
    )
    if object_ids is not None:
        q = q.where(BusinessObject.id.in_(object_ids))

    rows = list(db.execute(q).scalars().all())
    changed: list[dict[str, str]] = []
    skipped = 0
    want = ObjectType.purchase_order
    for obj in rows:
        # Confirm via latest linked subject
        subj = db.execute(
            select(RawEmail.subject)
            .where(RawEmail.object_id == obj.id)
            .order_by(RawEmail.received_at.desc().nullslast())
            .limit(1)
        ).scalar_one_or_none()
        if not subj or not _PO_SUBJECT.search(subj):
            skipped += 1
            continue
        if (
            (obj.primary_category or "").upper() == "PURCHASE_ORDER"
            and obj.object_type == want
        ):
            skipped += 1
            continue
        changed.append(
            {
                "code": obj.code,
                "subject": (subj or "")[:80],
                "from_cat": obj.primary_category or "",
                "from_type": obj.object_type.value,
                "to": "PURCHASE_ORDER/purchase_order",
            }
        )
        if dry_run:
            continue
        prev_cat = obj.primary_category
        prev_type = obj.object_type
        details_cls = DETAILS_CLS[want]
        if db.get(details_cls, obj.id) is None:
            db.add(details_cls(object_id=obj.id))
        obj.primary_category = "PURCHASE_ORDER"
        obj.object_type = want
        if prev_cat != "PURCHASE_ORDER":
            write_audit(
                db,
                entity="business_object",
                entity_id=obj.id,
                field="primary_category",
                old=prev_cat,
                new="PURCHASE_ORDER",
                reason="realign_po_subject",
            )
        if prev_type != want:
            write_audit(
                db,
                entity="business_object",
                entity_id=obj.id,
                field="object_type",
                old=prev_type.value,
                new=want.value,
                reason="realign_po_subject",
            )
    if not dry_run and changed:
        db.commit()
    return {
        "dry_run": dry_run,
        "scanned": len(rows),
        "changed": len(changed),
        "skipped": skipped,
        "samples": changed[:50],
    }
