from datetime import date
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.security import CurrentUser, get_current_user
from app.models.activity import Activity, ClassificationFeedback, RawEmail, RawEmailMailbox
from app.models.business_object import BusinessObject
from app.models.enums import ActivityType, ObjectType, SourceType, TriageState, UniversalStatus
from app.models.identity import Organization
from app.schemas.api import ClassifyIn, TriageDecisionIn, TriageDetailOut, TriageItemOut, TriageItemPage
from app.services import object_engine
from app.services.classification_label import classification_categories_for
from app.services.manual_classify import ASSIGNABLE_CATEGORIES, classify_raw_email
from app.services.object_documents import link_documents_for_raw_email
from app.services.workspace_filters import (
    apply_to_raw_email_query,
    filter_raw_by_company,
    parse_workspace_filters,
)

router = APIRouter(prefix="/api/triage", tags=["triage"])

DEFAULT_PAGE_SIZE = 100
MAX_PAGE_SIZE = 100


def _bucket(raw: RawEmail, category: str | None) -> str:
    if raw.object_id is None or not category or category == "UNKNOWN":
        return "unclassified"
    if category == "INFORMATION":
        return "information"
    if category == "PUBLICATIONS":
        return "publications"
    return "classified"


def _candidates(db: Session, ws=None) -> list[RawEmail]:
    query = (
        select(RawEmail)
        .where(
            RawEmail.triage_state.in_([TriageState.pending, TriageState.needs_review]),
            RawEmail.processing_state.notin_(["ignored"]),
        )
        .order_by(RawEmail.received_at.desc().nullslast())
    )
    if ws is not None and ws.active():
        query = apply_to_raw_email_query(query, ws)
    rows = list(db.execute(query).scalars().all())
    if ws is not None and ws.company:
        rows = filter_raw_by_company(db, rows, ws.company)
    return rows


def _mailbox_map(db: Session, raw_ids: list[UUID]) -> dict[UUID, list[str]]:
    if not raw_ids:
        return {}
    rows = db.execute(
        select(RawEmailMailbox.raw_email_id, RawEmailMailbox.mailbox).where(
            RawEmailMailbox.raw_email_id.in_(raw_ids)
        )
    ).all()
    grouped: dict[UUID, list[str]] = {}
    for raw_id, mailbox in rows:
        grouped.setdefault(raw_id, []).append(mailbox)
    return grouped


def _objects_by_id(db: Session, object_ids: list[UUID]) -> dict[UUID, BusinessObject]:
    if not object_ids:
        return {}
    rows = db.execute(select(BusinessObject).where(BusinessObject.id.in_(object_ids))).scalars().all()
    return {r.id: r for r in rows}


def _serialize_triage_item(
    raw: RawEmail,
    *,
    category: str | None,
    mailboxes: list[str],
    obj: BusinessObject | None = None,
) -> TriageItemOut:
    return TriageItemOut(
        raw_email_id=raw.id,
        subject=raw.subject,
        from_email=raw.from_email,
        received_at=raw.received_at,
        triage_state=raw.triage_state.value if raw.triage_state else "pending",
        processing_state=raw.processing_state,
        object_id=raw.object_id,
        object_code=obj.code if obj else None,
        object_type=obj.object_type.value if obj else None,
        classification_category=category,
        ai_confidence=obj.ai_confidence if obj else None,
        ai_summary=obj.ai_summary if obj else None,
        business_intent=obj.business_intent if obj else None,
        action_required=bool(obj.action_required) if obj else False,
        urgency=obj.urgency if obj else None,
        classification_deadline=obj.classification_deadline if obj else None,
        customer_or_supplier=obj.customer_or_supplier if obj else None,
        entity_name=obj.entity_name if obj else None,
        suggested_owner_id=obj.owner_id if obj else None,
        suggested_due_at=obj.due_at if obj else None,
        organization_id=obj.organization_id if obj else None,
        mailbox_count=len(mailboxes) or 1,
        mailboxes=mailboxes,
    )


def _attachment_meta(raw: RawEmail) -> list[dict]:
    out: list[dict] = []
    for att in raw.attachments or []:
        if isinstance(att, dict):
            out.append(
                {
                    "filename": att.get("filename") or att.get("name"),
                    "mime": att.get("mime") or att.get("mime_type"),
                    "document_id": att.get("document_id"),
                }
            )
        elif isinstance(att, str):
            out.append({"filename": att, "mime": None, "document_id": None})
    return out


@router.get("/summary")
def triage_summary(
    company: str | None = Query(None),
    keyword: str | None = Query(None),
    from_date: date | None = Query(None),
    to_date: date | None = Query(None),
    mailbox: list[str] | None = Query(None),
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    del user
    ws = parse_workspace_filters(
        company=company,
        keyword=keyword,
        from_date=from_date,
        to_date=to_date,
        mailbox=mailbox,
    )
    rows = _candidates(db, ws)
    categories = classification_categories_for(db, [r.object_id for r in rows if r.object_id])
    counts = {
        "classified": 0,
        "information": 0,
        "publications": 0,
        "unclassified": 0,
    }
    for raw in rows:
        bucket = _bucket(raw, categories.get(raw.object_id) if raw.object_id else None)
        counts[bucket] += 1
    return {"counts": counts, "categories": list(ASSIGNABLE_CATEGORIES)}


@router.get("", response_model=TriageItemPage)
def list_triage(
    tab: str = "classified",
    page: int = Query(1, ge=1),
    page_size: int = Query(DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
    company: str | None = Query(None),
    keyword: str | None = Query(None),
    from_date: date | None = Query(None),
    to_date: date | None = Query(None),
    mailbox: list[str] | None = Query(None),
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    del user  # auth gate only
    if tab not in {"classified", "information", "publications", "unclassified"}:
        raise HTTPException(
            400, "tab must be classified, information, publications, or unclassified"
        )
    page = max(1, page)
    page_size = min(MAX_PAGE_SIZE, max(1, page_size))
    ws = parse_workspace_filters(
        company=company,
        keyword=keyword,
        from_date=from_date,
        to_date=to_date,
        mailbox=mailbox,
    )
    rows = _candidates(db, ws)
    categories = classification_categories_for(db, [r.object_id for r in rows if r.object_id])
    selected = [
        r
        for r in rows
        if _bucket(r, categories.get(r.object_id) if r.object_id else None) == tab
    ]
    total = len(selected)
    start = (page - 1) * page_size
    page_rows = selected[start : start + page_size]
    boxes = _mailbox_map(db, [r.id for r in page_rows])
    objs = _objects_by_id(db, [r.object_id for r in page_rows if r.object_id])
    out: list[TriageItemOut] = []
    for r in page_rows:
        mailboxes = boxes.get(r.id, [])
        out.append(
            _serialize_triage_item(
                r,
                category=categories.get(r.object_id) if r.object_id else None,
                mailboxes=mailboxes,
                obj=objs.get(r.object_id) if r.object_id else None,
            )
        )
    return TriageItemPage(items=out, total=total, page=page, page_size=page_size)


@router.get("/{raw_email_id}", response_model=TriageDetailOut)
def get_triage_item(
    raw_email_id: UUID,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    """Full email body + metadata for reading before classify / accept."""
    del user  # auth gate only
    raw = db.get(RawEmail, raw_email_id)
    if not raw:
        raise HTTPException(404, "Not found")
    category = None
    obj = None
    if raw.object_id:
        category = classification_categories_for(db, [raw.object_id]).get(raw.object_id)
        obj = db.get(BusinessObject, raw.object_id)
    mailboxes = _mailbox_map(db, [raw.id]).get(raw.id, [])
    base = _serialize_triage_item(raw, category=category, mailboxes=mailboxes, obj=obj)
    return TriageDetailOut(
        **base.model_dump(),
        to_emails=list(raw.to_emails or []),
        cc_emails=list(raw.cc_emails or []),
        body_text=raw.body_text,
        body_html=raw.body_html,
        attachments=_attachment_meta(raw),
    )


@router.post("/{raw_email_id}/classify")
def classify_item(
    raw_email_id: UUID,
    body: ClassifyIn,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    raw = db.get(RawEmail, raw_email_id)
    if not raw:
        raise HTTPException(404, "Not found")
    obj = classify_raw_email(db, raw, body.classification_category, changed_by=user.id)
    db.commit()
    return {
        "ok": True,
        "object_id": str(obj.id),
        "object_code": obj.code,
        "object_type": obj.object_type.value,
        "classification_category": body.classification_category.strip().upper().replace(" ", "_"),
    }


@router.post("/{raw_email_id}/decide")
def decide(
    raw_email_id: UUID,
    body: TriageDecisionIn,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    raw = db.get(RawEmail, raw_email_id)
    if not raw:
        raise HTTPException(404, "Not found")
    obj = db.get(BusinessObject, raw.object_id) if raw.object_id else None

    if body.action == "reject":
        raw.triage_state = TriageState.rejected
        raw.processing_state = "ignored"
        db.add(
            ClassificationFeedback(
                raw_email_id=raw.id,
                predicted_type=obj.object_type if obj else None,
                predicted_conf=obj.ai_confidence if obj else None,
                rejected=True,
                corrected_by=user.id,
            )
        )
        if obj:
            object_engine.change_status(
                db, obj, UniversalStatus.cancelled, changed_by=user.id
            )
        db.commit()
        return {"ok": True, "action": "reject"}

    if body.owner_id is not None:
        from app.models.assignee import Assignee

        assignee = db.get(Assignee, body.owner_id)
        if not assignee or not assignee.is_active:
            raise HTTPException(400, "Invalid or inactive assignee")

    if body.create_organization_name:
        org = Organization(legal_name=body.create_organization_name)
        if raw.from_email and "@" in raw.from_email:
            org.email_domains = [raw.from_email.split("@")[-1].lower()]
        db.add(org)
        db.flush()
        body.organization_id = org.id

    if obj is None:
        otype = ObjectType(body.object_type or "information")
        obj = object_engine.create_business_object(
            db,
            object_type=otype,
            title=body.title or raw.subject or "Untitled",
            owner_id=body.owner_id,
            organization_id=body.organization_id,
            next_action=body.next_action or "Review",
            due_at=body.due_at,
            source_type=SourceType.gmail,
            source_ref=str(raw.rfc_message_id or raw.id),
            created_by=user.id,
        )
        raw.object_id = obj.id
        link_documents_for_raw_email(db, raw)
    else:
        if body.title:
            obj.title = body.title
        if body.owner_id is not None:
            object_engine.change_owner(db, obj, body.owner_id, changed_by=user.id)
        if body.due_at is not None:
            object_engine.change_due(db, obj, body.due_at, changed_by=user.id)
        if body.priority:
            object_engine.change_priority(db, obj, body.priority, changed_by=user.id)
        if body.organization_id is not None:
            object_engine.update_load_bearing_field(
                db, obj, "organization_id", body.organization_id, changed_by=user.id
            )
        if body.next_action:
            obj.next_action = body.next_action
        if body.object_type and body.object_type != obj.object_type.value:
            # record correction only; type change of existing object is rare in MVP
            pass
        link_documents_for_raw_email(db, raw)

    if body.action in ("accept", "edit", "reassign"):
        raw.triage_state = TriageState.accepted
        raw.processing_state = "linked"
        if obj.status in (UniversalStatus.new, UniversalStatus.triage):
            object_engine.change_status(
                db,
                obj,
                UniversalStatus.assigned if obj.owner_id else UniversalStatus.triage,
                changed_by=user.id,
            )
        db.add(
            ClassificationFeedback(
                raw_email_id=raw.id,
                predicted_type=obj.object_type,
                predicted_conf=obj.ai_confidence,
                corrected_type=obj.object_type,
                rejected=False,
                corrected_by=user.id,
            )
        )
        db.add(
            Activity(
                object_id=obj.id,
                user_id=user.id,
                activity_type=ActivityType.ai_action,
                source_type_val=SourceType.system,
                description=f"Triage {body.action}",
                changes={"action": body.action},
            )
        )

    db.commit()
    return {"ok": True, "action": body.action, "object_id": str(obj.id)}


@router.post("/bulk-accept")
def bulk_accept(
    ids: list[UUID],
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    accepted = 0
    for rid in ids:
        raw = db.get(RawEmail, rid)
        if not raw or not raw.object_id:
            continue
        obj = db.get(BusinessObject, raw.object_id)
        if not obj or obj.ai_confidence is None or float(obj.ai_confidence) < 0.95:
            continue
        raw.triage_state = TriageState.accepted
        raw.processing_state = "linked"
        if obj.status in (UniversalStatus.new, UniversalStatus.triage):
            object_engine.change_status(
                db,
                obj,
                UniversalStatus.assigned if obj.owner_id else UniversalStatus.triage,
                changed_by=user.id,
            )
        accepted += 1
    db.commit()
    return {"accepted": accepted}
