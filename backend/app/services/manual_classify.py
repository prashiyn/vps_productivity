"""Human classification corrections. Does not invent object types."""

from __future__ import annotations

import uuid

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.models.activity import Activity, ClassificationFeedback
from app.models.business_object import BusinessObject
from app.models.enums import ActivityType, ObjectType, SourceType, TriageState, UniversalStatus
from app.schemas.ai_contracts import CATEGORY_TO_OBJECT_TYPE, CLASSIFICATION_CATEGORIES, IGNORE_CATEGORIES
from app.services import object_engine
from app.services.object_documents import link_documents_for_raw_email

ASSIGNABLE_CATEGORIES: tuple[str, ...] = tuple(
    c for c in CLASSIFICATION_CATEGORIES if c not in IGNORE_CATEGORIES and c != "UNKNOWN"
)


def normalize_category(raw: str) -> str:
    category = raw.strip().upper().replace(" ", "_").replace("/", "_")
    if category not in ASSIGNABLE_CATEGORIES:
        raise HTTPException(400, f"Unknown classification category: {raw}")
    return category


def apply_manual_classification(
    db: Session,
    obj: BusinessObject,
    category: str,
    *,
    changed_by: uuid.UUID | None,
    raw_email_id: uuid.UUID | None = None,
) -> BusinessObject:
    category = normalize_category(category)
    new_type = ObjectType(CATEGORY_TO_OBJECT_TYPE[category])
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
    return obj


def classify_raw_email(
    db: Session,
    raw,
    category: str,
    *,
    changed_by: uuid.UUID | None,
) -> BusinessObject:
    category = normalize_category(category)
    obj = db.get(BusinessObject, raw.object_id) if raw.object_id else None
    if obj is None:
        obj = object_engine.create_business_object(
            db,
            object_type=ObjectType(CATEGORY_TO_OBJECT_TYPE[category]),
            title=raw.subject or "Untitled",
            description=(raw.body_text or "")[:500] or None,
            status=UniversalStatus.triage,
            next_action="Review classification",
            source_type=SourceType.gmail,
            source_ref=str(raw.id),
            created_by=changed_by,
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
