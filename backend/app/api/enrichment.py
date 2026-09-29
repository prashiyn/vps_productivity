from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.security import CurrentUser, get_current_user
from app.models.activity import Activity, Document
from app.models.business_object import BusinessObject
from app.models.enums import ActivityType, ObjectType, SourceType, TaskStatus
from app.schemas.api import EnrichmentConfirmIn, EnrichmentIn, EnrichmentProposalOut
from app.services import object_engine
from app.services.rbac import user_can_view_object

router = APIRouter(prefix="/api/objects", tags=["enrichment"])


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
    try:
        from app.ai.service import get_ai_service

        ai = get_ai_service()
        result = ai.parse_enrichment(
            {"code": obj.code, "title": obj.title, "object_type": obj.object_type.value},
            body.text,
        )
        data = result.model_dump() if hasattr(result, "model_dump") else result
    except Exception:
        data = {
            "summary": body.text[:200],
            "field_updates": [],
            "suggested_tasks": [],
            "commitments": [],
            "activity_type": body.kind,
        }

    atype = {
        "note": ActivityType.note,
        "phone_call": ActivityType.phone_call,
        "verbal_conversation": ActivityType.verbal_conversation,
    }.get(body.kind, ActivityType.note)

    activity = Activity(
        object_id=obj.id,
        user_id=user.id,
        activity_type=atype,
        source_type_val=SourceType.manual,
        description=data.get("summary") or body.text[:240],
        original_text=body.text,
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
    data = activity.ai_interpretation or {}
    if body.apply_field_updates:
        for fu in data.get("field_updates") or []:
            field = fu.get("field")
            value = fu.get("value")
            if field in {"due_at", "priority", "owner_id", "status", "organization_id"}:
                object_engine.update_load_bearing_field(
                    db, obj, field, value, changed_by=user.id, reason="enrichment_confirm"
                )
            elif field == "next_action":
                obj.next_action = value
            elif field == "technical_requirements" and obj.object_type == ObjectType.rfq:
                from app.models.details import RfqDetails

                details = db.get(RfqDetails, obj.id)
                if details:
                    existing = details.technical_requirements or ""
                    details.technical_requirements = (existing + "\n" + str(value)).strip()
            elif field == "quotation_deadline" and obj.object_type == ObjectType.rfq:
                from app.models.details import RfqDetails
                from datetime import datetime

                details = db.get(RfqDetails, obj.id)
                if details and value:
                    details.quotation_deadline = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
                    object_engine.change_due(db, obj, details.quotation_deadline, changed_by=user.id)
    if body.apply_tasks:
        for task in data.get("suggested_tasks") or []:
            title = task.get("title") or "Task"
            child = object_engine.create_business_object(
                db,
                object_type=ObjectType.task,
                title=title,
                owner_id=(body.task_assignees or {}).get(title) or user.id,
                source_type=SourceType.manual,
                details={"parent_object_id": obj.id, "assignee_id": user.id, "task_status": TaskStatus.open},
                created_by=user.id,
            )
            db.add(
                Activity(
                    object_id=obj.id,
                    user_id=user.id,
                    activity_type=ActivityType.task_created,
                    description=f"Created task {child.code}: {title}",
                )
            )
    db.commit()
    return {"ok": True}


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
    try:
        from app.services.storage import put_bytes

        storage_ref, content_hash = put_bytes(file.filename or "upload.bin", content, file.content_type)
    except Exception:
        import hashlib

        content_hash = hashlib.sha256(content).hexdigest()
        storage_ref = f"local/{object_id}/{content_hash}_{file.filename}"
    doc = Document(
        object_id=object_id,
        filename=file.filename or "upload.bin",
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
            description=f"Uploaded {doc.filename}",
            attachments=[{"filename": doc.filename, "storage_ref": storage_ref}],
        )
    )
    db.commit()
    return {"id": str(doc.id), "storage_ref": storage_ref}
