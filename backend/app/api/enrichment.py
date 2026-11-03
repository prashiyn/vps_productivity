"""Thread enrichment: propose field updates / tasks, apply only on confirm."""

from __future__ import annotations

import hashlib
import logging
from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.security import CurrentUser, get_current_user
from app.models.activity import Activity, Document
from app.models.business_object import BusinessObject
from app.models.enums import ActivityType, SourceType
from app.schemas.ai_contracts import EnrichmentResult, ObjectContext
from app.schemas.api import EnrichmentConfirmIn, EnrichmentIn, EnrichmentProposalOut
from app.services.enrichment_apply import apply_enrichment_confirm
from app.services.rbac import (
    filter_member_enrichment_fields,
    is_manager,
    user_can_view_object,
    validate_member_due_enrichment,
)

router = APIRouter(prefix="/api/objects", tags=["enrichment"])
logger = logging.getLogger(__name__)

KIND_TO_ACTIVITY: dict[str, ActivityType] = {
    "note": ActivityType.note,
    "phone_call": ActivityType.phone_call,
    "verbal_conversation": ActivityType.verbal_conversation,
}


def _object_context(obj: BusinessObject) -> ObjectContext:
    return ObjectContext(
        object_code=obj.code,
        object_type=obj.object_type.value if hasattr(obj.object_type, "value") else str(obj.object_type),
        title=obj.title,
        organization_name=obj.entity_name,
        status=obj.status.value if hasattr(obj.status, "value") else str(obj.status),
        details={
            "priority": obj.priority.value if hasattr(obj.priority, "value") else str(obj.priority),
            "next_action": obj.next_action,
            "due_at": obj.due_at.isoformat() if obj.due_at else None,
        },
    )


def _run_parse_enrichment(obj: BusinessObject, text: str, kind: str) -> EnrichmentResult:
    from app.ai.service import get_ai_service

    ai = get_ai_service()
    result = ai.parse_enrichment(_object_context(obj), text)
    if not isinstance(result, EnrichmentResult):
        result = EnrichmentResult.model_validate(result)
    if kind in KIND_TO_ACTIVITY:
        result.activity_type = kind
    return result


@router.post("/{object_id}/enrich", response_model=EnrichmentProposalOut)
def enrich(
    object_id: UUID,
    body: EnrichmentIn,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    obj = db.get(BusinessObject, object_id)
    if not obj or not user_can_view_object(db, user, obj):
        raise HTTPException(404)
    text = (body.text or "").strip()
    if not text:
        raise HTTPException(400, detail="text is required")
    kind = body.kind if body.kind in KIND_TO_ACTIVITY else "note"

    try:
        result = _run_parse_enrichment(obj, text, kind)
        data = result.model_dump(mode="json")
    except Exception as exc:
        # Do not persist a fake empty proposal — that looks like "AI found no tasks".
        logger.warning("parse_enrichment failed for %s: %s", obj.code, exc)
        detail = str(exc)
        if "RateLimitError" in type(exc).__name__ or "429" in detail or "RESOURCE_EXHAUSTED" in detail:
            raise HTTPException(
                status_code=503,
                detail=(
                    "Enrichment AI is rate-limited right now (primary and fallback). "
                    "Retry Parse & propose in a few minutes — your note was not saved."
                ),
            ) from exc
        raise HTTPException(
            status_code=502,
            detail=f"Enrichment AI failed: {detail[:400]}",
        ) from exc

    activity = Activity(
        object_id=obj.id,
        user_id=user.id,
        activity_type=KIND_TO_ACTIVITY[kind],
        source_type_val=SourceType.manual,
        description=data.get("summary") or text[:240],
        original_text=text,
        ai_interpretation=data,
    )
    db.add(activity)
    db.commit()
    db.refresh(activity)
    return EnrichmentProposalOut(
        activity_id=activity.id,
        summary=data.get("summary"),
        field_updates=data.get("field_updates") or [],
        suggested_tasks=data.get("suggested_tasks") or [],
        commitments=data.get("commitments") or [],
        confirmed=False,
    )


@router.post("/{object_id}/enrich/confirm")
def confirm_enrichment(
    object_id: UUID,
    body: EnrichmentConfirmIn,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    obj = db.get(BusinessObject, object_id)
    activity = db.get(Activity, body.activity_id)
    if not obj or not activity or activity.object_id != object_id:
        raise HTTPException(404)
    if not user_can_view_object(db, user, obj):
        raise HTTPException(404)

    selected_fields = body.selected_fields
    apply_fields = body.apply_field_updates
    if apply_fields and not is_manager(user):
        raw_updates = list((activity.ai_interpretation or {}).get("field_updates") or [])
        if selected_fields is not None:
            allow = set(selected_fields)
            raw_updates = [fu for fu in raw_updates if fu.get("field") in allow]
        filtered = filter_member_enrichment_fields(raw_updates, role=user.role)
        validate_member_due_enrichment(
            filtered, current_next_action=obj.next_action, role=user.role
        )
        selected_fields = [fu.get("field") for fu in filtered if fu.get("field")]
        apply_fields = bool(selected_fields)

    try:
        applied = apply_enrichment_confirm(
            db,
            obj,
            activity,
            user_id=user.id,
            user_email=user.email,
            apply_field_updates=apply_fields,
            apply_tasks=body.apply_tasks,
            apply_commitments=body.apply_commitments,
            selected_fields=selected_fields,
            task_assignees=body.task_assignees,
            refresh_summary=True,
        )
    except ValueError as exc:
        raise HTTPException(409, detail=str(exc)) from exc
    db.commit()
    return {"ok": True, "applied": applied}


@router.post("/{object_id}/documents")
async def upload_document(
    object_id: UUID,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    obj = db.get(BusinessObject, object_id)
    if not obj or not user_can_view_object(db, user, obj):
        raise HTTPException(404)
    content = await file.read()
    if not content:
        raise HTTPException(400, detail="empty file")
    filename = file.filename or "upload.bin"
    try:
        from app.services.storage import put_bytes

        storage_ref, content_hash = put_bytes(filename, content, file.content_type)
    except Exception:
        content_hash = hashlib.sha256(content).hexdigest()
        storage_ref = f"local/{object_id}/{content_hash}_{filename}"
    doc = Document(
        object_id=object_id,
        filename=filename,
        content_hash=content_hash,
        mime_type=file.content_type,
        storage_ref=storage_ref,
    )
    db.add(doc)
    db.add(
        Activity(
            object_id=object_id,
            user_id=user.id,
            activity_type=ActivityType.document_uploaded,
            description=f"Uploaded {filename}",
            attachments=[{"filename": filename, "storage_ref": storage_ref}],
        )
    )
    db.commit()
    db.refresh(doc)
    return {"id": str(doc.id), "storage_ref": storage_ref, "filename": filename}
