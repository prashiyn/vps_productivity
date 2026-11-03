"""Human classification corrections. Does not invent object types."""

from __future__ import annotations

import uuid

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.activity import Activity, ClassificationFeedback, RawEmail
from app.models.business_object import BusinessObject
from app.models.enums import ActivityType, ObjectType, SourceType, TriageState, UniversalStatus
from app.ai.summary_families import resolve_summary_family
from app.schemas.ai_contracts import (
    CATEGORY_TO_OBJECT_TYPE,
    CLASSIFICATION_CATEGORIES,
    IGNORE_CATEGORIES,
)
from app.services import object_engine
from app.services.object_documents import link_documents_for_raw_email
from app.services.operator_labels import active_category_labels, get_category_by_key


def assignable_categories(db: Session | None = None) -> tuple[str, ...]:
    """Code business categories ∪ active admin-managed categories."""
    base = [
        c
        for c in CLASSIFICATION_CATEGORIES
        if c not in {"UNKNOWN", "PERSONAL", "IRRELEVANT"}
    ]
    if db is None:
        return tuple(dict.fromkeys(base))
    extra = [row.key for row in active_category_labels(db) if row.key not in base]
    return tuple(dict.fromkeys([*base, *extra]))


# Static fallback for imports/tests without a DB session.
ASSIGNABLE_CATEGORIES: tuple[str, ...] = assignable_categories(None)


def normalize_category(raw: str, db: Session | None = None) -> str:
    category = raw.strip().upper().replace(" ", "_").replace("/", "_")
    allowed = set(assignable_categories(db))
    if category not in allowed:
        raise HTTPException(400, f"Unknown classification category: {raw}")
    return category


def category_is_ignore(db: Session, category: str) -> bool:
    if category in IGNORE_CATEGORIES:
        return True
    row = get_category_by_key(db, category)
    if row and bool((row.config or {}).get("ignore")):
        return True
    return False


def category_object_type(db: Session, category: str) -> str | None:
    if category in CATEGORY_TO_OBJECT_TYPE:
        return CATEGORY_TO_OBJECT_TYPE[category]
    row = get_category_by_key(db, category)
    if row:
        ot = (row.config or {}).get("object_type") or "information"
        return str(ot)
    return None


def _collect_chain_emails(db: Session, raw: RawEmail | None, obj: BusinessObject | None) -> list[RawEmail]:
    """All raw emails in the same Gmail thread and/or linked to the same object."""
    by_id: dict[uuid.UUID, RawEmail] = {}
    seeds: list[RawEmail] = []
    if raw is not None:
        by_id[raw.id] = raw
        seeds.append(raw)
    if obj is not None:
        for row in db.execute(select(RawEmail).where(RawEmail.object_id == obj.id)).scalars():
            by_id[row.id] = row
            seeds.append(row)

    thread_ids = {e.thread_id for e in seeds if e.thread_id is not None}
    object_ids = {e.object_id for e in seeds if e.object_id is not None}
    if obj is not None:
        object_ids.add(obj.id)

    if thread_ids:
        for row in db.execute(select(RawEmail).where(RawEmail.thread_id.in_(thread_ids))).scalars():
            by_id[row.id] = row
    if object_ids:
        for row in db.execute(select(RawEmail).where(RawEmail.object_id.in_(object_ids))).scalars():
            by_id[row.id] = row
    return list(by_id.values())


def apply_ignore(
    db: Session,
    *,
    raw: RawEmail | None = None,
    obj: BusinessObject | None = None,
    changed_by: uuid.UUID | None,
) -> dict:
    """Mark the email chain ignored and cancel any linked business object."""
    if raw is None and obj is None:
        raise HTTPException(400, "Nothing to ignore")

    emails = _collect_chain_emails(db, raw, obj)
    object_ids: set[uuid.UUID] = set()
    if obj is not None:
        object_ids.add(obj.id)
    for email in emails:
        if email.object_id is not None:
            object_ids.add(email.object_id)

    for email in emails:
        email.processing_state = "ignored"
        email.triage_state = TriageState.rejected
        db.add(
            ClassificationFeedback(
                raw_email_id=email.id,
                predicted_type=None,
                corrected_type=None,
                rejected=True,
                corrected_by=changed_by,
            )
        )

    cancelled: list[str] = []
    for oid in object_ids:
        business = db.get(BusinessObject, oid)
        if business is None:
            continue
        if business.status != UniversalStatus.cancelled:
            object_engine.change_status(
                db, business, UniversalStatus.cancelled, changed_by=changed_by
            )
        db.add(
            Activity(
                object_id=business.id,
                user_id=changed_by,
                activity_type=ActivityType.ai_action,
                source_type_val=SourceType.manual,
                description="Classification set to IGNORE — removed from all flows",
                ai_interpretation={
                    "classification": {
                        "primary_category": "IGNORE",
                        "confidence": 1.0,
                        "source": "manual",
                    }
                },
                changes={"classification_category": "IGNORE", "ignored": True},
            )
        )
        cancelled.append(str(business.id))

    return {
        "status": "ignored",
        "classification_category": "IGNORE",
        "ignored_email_ids": [str(e.id) for e in emails],
        "cancelled_object_ids": cancelled,
    }


def apply_manual_classification(
    db: Session,
    obj: BusinessObject,
    category: str,
    *,
    changed_by: uuid.UUID | None,
    raw_email_id: uuid.UUID | None = None,
) -> BusinessObject | dict:
    category = normalize_category(category, db)
    if category_is_ignore(db, category):
        return apply_ignore(db, obj=obj, changed_by=changed_by)

    type_str = category_object_type(db, category)
    if not type_str:
        raise HTTPException(400, f"No object type mapping for category: {category}")
    new_type = ObjectType(type_str)
    previous_type = obj.object_type
    if previous_type != new_type:
        details_cls = object_engine.DETAILS_CLS[new_type]
        if db.get(details_cls, obj.id) is None:
            db.add(details_cls(object_id=obj.id))
        obj.object_type = new_type
        object_engine.write_audit(
            db,
            entity="business_object",
            entity_id=obj.id,
            field="object_type",
            old=previous_type.value,
            new=new_type.value,
            changed_by=changed_by,
            reason="manual_classification",
        )

    previous_category = obj.primary_category
    obj.primary_category = category
    # Human label is confirmed. Leave ai_confidence alone so auto-create
    # metrics still reflect the model; triage treats "manual" as pre-confirmed.
    obj.classifier_version = "manual"
    try:
        obj.summary_family = resolve_summary_family(category)
    except ValueError:
        obj.summary_family = None

    db.add(
        Activity(
            object_id=obj.id,
            user_id=changed_by,
            activity_type=ActivityType.ai_action,
            source_type_val=SourceType.manual,
            description=f"Classification set to {category}",
            ai_interpretation={
                "classification": {
                    "primary_category": category,
                    "confidence": 1.0,
                    "source": "manual",
                }
            },
            changes={
                "classification_category": category,
                "previous_classification_category": previous_category,
                "object_type": new_type.value,
                "previous_object_type": previous_type.value,
            },
        )
    )
    if raw_email_id is not None:
        db.add(
            ClassificationFeedback(
                raw_email_id=raw_email_id,
                predicted_type=previous_type,
                corrected_type=new_type,
                rejected=False,
                corrected_by=changed_by,
            )
        )
    from app.services.owner_assignment import apply_owner_assignment_rule

    apply_owner_assignment_rule(db, obj, changed_by=changed_by)
    return obj


def classify_raw_email(
    db: Session,
    raw,
    category: str,
    *,
    changed_by: uuid.UUID | None,
) -> BusinessObject | dict:
    category = normalize_category(category, db)
    if category_is_ignore(db, category):
        obj = db.get(BusinessObject, raw.object_id) if raw.object_id else None
        return apply_ignore(db, raw=raw, obj=obj, changed_by=changed_by)

    type_str = category_object_type(db, category)
    if not type_str:
        raise HTTPException(400, f"No object type mapping for category: {category}")

    obj = db.get(BusinessObject, raw.object_id) if raw.object_id else None
    if obj is None:
        # Same conversation already has an object — do not open a second one.
        from app.services.apply_extraction import _find_thread_object

        obj = _find_thread_object(db, raw)
        if obj is not None:
            raw.object_id = obj.id
            raw.processing_state = "linked"
            if raw.triage_state not in (TriageState.accepted, TriageState.rejected):
                raw.triage_state = TriageState.pending
            link_documents_for_raw_email(db, raw)
    if obj is None:
        obj = object_engine.create_business_object(
            db,
            object_type=ObjectType(type_str),
            title=raw.subject or "Untitled",
            description=(raw.body_text or "")[:500] or None,
            status=UniversalStatus.triage,
            next_action="Review classification",
            source_type=SourceType.gmail,
            source_ref=str(raw.id),
            created_by=changed_by,
            # Keep code prefix + sequence aligned with AI creates (e.g. PO vs purchase_order).
            primary_category=category,
        )
        raw.object_id = obj.id
        raw.processing_state = "classified"
        if raw.triage_state not in (TriageState.accepted, TriageState.rejected):
            raw.triage_state = TriageState.pending
        link_documents_for_raw_email(db, raw)
    apply_manual_classification(
        db,
        obj,
        category,
        changed_by=changed_by,
        raw_email_id=raw.id,
    )
    return obj
