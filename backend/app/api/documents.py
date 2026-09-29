"""Document download endpoints."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.security import CurrentUser, get_current_user
from app.models.activity import Document
from app.models.business_object import BusinessObject
from app.services import storage
from app.services.rbac import user_can_view_object

router = APIRouter(prefix="/api/documents", tags=["documents"])


@router.get("/{document_id}/download")
def download_document(
    document_id: UUID,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    doc = db.get(Document, document_id)
    if not doc:
        raise HTTPException(404, "Document not found")
    if doc.object_id:
        obj = db.get(BusinessObject, doc.object_id)
        if obj and not user_can_view_object(db, user, obj):
            raise HTTPException(404, "Document not found")
    try:
        data = storage.get_bytes(doc.storage_ref)
    except Exception as exc:
        raise HTTPException(404, f"File missing in storage: {exc}") from exc

    filename = doc.filename or "attachment"
    # Avoid breaking Content-Disposition with quotes/newlines
    safe_name = filename.replace('"', "_").replace("\n", " ").replace("\r", " ")
    media = doc.mime_type or "application/octet-stream"
    return Response(
        content=data,
        media_type=media,
        headers={
            "Content-Disposition": f'attachment; filename="{safe_name}"',
            "Cache-Control": "private, max-age=60",
        },
    )
