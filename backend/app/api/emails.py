"""Live Gmail re-fetch for email display / attachment download."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.security import CurrentUser, get_current_user
from app.models.activity import RawEmail
from app.models.business_object import BusinessObject
from app.services.download_headers import content_disposition_attachment
from app.services.live_gmail import download_live_attachment, fetch_live_email
from app.services.rbac import user_can_view_object

router = APIRouter(prefix="/api/emails", tags=["emails"])


def _assert_can_view_raw(db: Session, user: CurrentUser, raw: RawEmail) -> None:
    if raw.object_id:
        obj = db.get(BusinessObject, raw.object_id)
        if obj and not user_can_view_object(db, user, obj):
            raise HTTPException(404, "Not found")
    # Unlinked triage mail: any authenticated operator may view (same as triage API)


@router.get("/{raw_email_id}/live")
def get_live_email(
    raw_email_id: UUID,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    raw = db.get(RawEmail, raw_email_id)
    if not raw:
        raise HTTPException(404, "Not found")
    _assert_can_view_raw(db, user, raw)
    try:
        return fetch_live_email(db, raw_email_id)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.get("/{raw_email_id}/live-attachment")
def get_live_attachment(
    raw_email_id: UUID,
    attachment_id: str = Query(..., min_length=1),
    filename: str | None = Query(None),
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    raw = db.get(RawEmail, raw_email_id)
    if not raw:
        raise HTTPException(404, "Not found")
    _assert_can_view_raw(db, user, raw)
    try:
        data, resolved_name, mime = download_live_attachment(
            db, raw_email_id, attachment_id
        )
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    return Response(
        content=data,
        media_type=mime or "application/octet-stream",
        headers={
            "Content-Disposition": content_disposition_attachment(filename or resolved_name),
            "Cache-Control": "private, max-age=60",
        },
    )
