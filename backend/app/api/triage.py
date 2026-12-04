from datetime import date, datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session, defer

from app.core.db import get_db
from app.core.security import CurrentUser, UserRole, get_current_user, require_roles
from app.models.activity import Activity, ClassificationFeedback, RawEmail, RawEmailMailbox
from app.models.assignee import Assignee
from app.models.business_object import BusinessObject
from app.models.enums import ActivityType, ObjectType, SourceType, TriageState, UniversalStatus
from app.models.identity import Organization
from app.schemas.api import ClassifyIn, BulkClassifyIn, TriageDecisionIn, TriageDetailOut, TriageItemOut, TriageItemPage
from app.services import object_engine
from app.services.classification_label import classification_categories_for
from app.services.classification_rules import mailboxes_by_object, match_classification_rule
from app.services.email_body_clean import strip_noise_footers
from app.services.manual_classify import assignable_categories, classify_raw_email
from app.services.object_documents import link_documents_for_raw_email
from app.services.workspace_filters import (
    apply_to_raw_email_query,
    filter_raw_by_company,
    parse_workspace_filters,
)

router = APIRouter(
    prefix="/api/triage",
    tags=["triage"],
    dependencies=[Depends(require_roles(UserRole.admin, UserRole.manager))],
)

DEFAULT_PAGE_SIZE = 100
MAX_PAGE_SIZE = 100


# Confidence tabs (docs/02 Screen 1 / docs/06 §6). Thresholds from Settings.
CONFIDENCE_TABS = frozenset({"pre_confirmed", "suggested", "needs_review"})
# Legacy category tabs — still accepted for old links; mapped in list/summary.
CATEGORY_TABS = frozenset({"classified", "information", "publications", "unclassified"})


def _category_bucket(raw: RawEmail, category: str | None) -> str:
    if raw.object_id is None or not category or category == "UNKNOWN":
        return "unclassified"
    if category == "INFORMATION":
        return "information"
    if category == "PUBLICATIONS":
        return "publications"
    return "classified"


def _confidence_bucket(
    raw: RawEmail,
    category: str | None,
    confidence: float | None,
    *,
    auto: float,
    suggest: float,
    db: Session | None = None,
    mailboxes: list[str] | None = None,
    manual: bool = False,
) -> str:
    """Route into pre_confirmed / suggested / needs_review.

    Classification nudge rules may promote the suggested band → pre_confirmed when
    category + mailbox + min_confidence match (docs/06 §6).
    A human classification (`manual`) is already confirmed, so it leaves Needs review
    even when the model confidence is missing or below the suggest threshold.
    """
    unclassified = raw.object_id is None or not category or category == "UNKNOWN"
    if unclassified:
        return "needs_review"
    if confidence is None:
        # A human label with no model score is confirmed; an AI miss stays in review.
        return "pre_confirmed" if manual else "needs_review"
    try:
        c = float(confidence)
    except (TypeError, ValueError):
        return "pre_confirmed" if manual else "needs_review"
    if c >= auto:
        return "pre_confirmed"
    if c >= suggest:
        if db is not None:
            rule = match_classification_rule(
                db,
                category=category,
                confidence=c,
                mailboxes=mailboxes or [],
            )
            if rule is not None:
                return "pre_confirmed"
        return "suggested"
    return "pre_confirmed" if manual else "needs_review"


def _thresholds() -> tuple[float, float]:
    from app.core.config import get_settings

    s = get_settings()
    auto = float(s.ai_confidence_auto)
    suggest = float(s.ai_confidence_suggest)
    # Guard inverted config
    if suggest > auto:
        suggest = auto
    return auto, suggest


def _candidates(db: Session, ws=None) -> list[RawEmail]:
    query = (
        select(RawEmail)
        .options(
            defer(RawEmail.body_html),
            defer(RawEmail.body_text),
            defer(RawEmail.raw_headers),
        )
        .where(
            RawEmail.triage_state.in_([TriageState.pending, TriageState.needs_review]),
            RawEmail.processing_state.notin_(["ignored"]),
        )
        .order_by(RawEmail.received_at.desc().nullslast())
    )
    if ws is not None and ws.active():
        query = apply_to_raw_email_query(query, ws, now=datetime.now(timezone.utc))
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
        related_email_count=1,
    )


def _collapse_by_object(
    selected: list[RawEmail],
) -> tuple[list[RawEmail], dict[UUID, int]]:
    """One Triage card per business object (latest email); keep unlinked emails as-is.

    Returns (representatives in original order, object_id → pending email count).
    """
    counts: dict[UUID, int] = {}
    for r in selected:
        if r.object_id:
            counts[r.object_id] = counts.get(r.object_id, 0) + 1
    seen: set[UUID] = set()
    out: list[RawEmail] = []
    for r in selected:
        if r.object_id is None:
            out.append(r)
            continue
        if r.object_id in seen:
            continue
        seen.add(r.object_id)
        out.append(r)
    return out, counts


def _accept_object_triage_siblings(
    db: Session,
    *,
    object_id: UUID,
    except_raw_id: UUID,
) -> int:
    """Mark other pending/needs_review emails on this object as accepted (same chain)."""
    siblings = list(
        db.execute(
            select(RawEmail).where(
                RawEmail.object_id == object_id,
                RawEmail.id != except_raw_id,
                RawEmail.triage_state.in_(
                    [TriageState.pending, TriageState.needs_review]
                ),
                RawEmail.processing_state.notin_(["ignored"]),
            )
        )
        .scalars()
        .all()
    )
    for sib in siblings:
        sib.triage_state = TriageState.accepted
        if sib.processing_state in ("classified", "review", "pending"):
            sib.processing_state = "linked"
    return len(siblings)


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
    owner: str | None = Query(None),
    due: str | None = Query(None),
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
        owner=owner,
        due=due,
    )
    rows = _candidates(db, ws)
    categories = classification_categories_for(db, [r.object_id for r in rows if r.object_id])
    objs = _objects_by_id(db, [r.object_id for r in rows if r.object_id])
    boxes = _mailbox_map(db, [r.id for r in rows])
    boxes_by_object = mailboxes_by_object(rows, boxes)
    auto, suggest = _thresholds()
    counts = {
        "pre_confirmed": 0,
        "suggested": 0,
        "needs_review": 0,
        # Legacy category counts (kept for any old clients)
        "classified": 0,
        "information": 0,
        "publications": 0,
        "unclassified": 0,
    }
    # Count unique objects (plus unlinked emails) so tab badges match collapsed cards.
    seen_conf: dict[str, set[UUID | str]] = {
        "pre_confirmed": set(),
        "suggested": set(),
        "needs_review": set(),
    }
    seen_cat: dict[str, set[UUID | str]] = {
        "classified": set(),
        "information": set(),
        "publications": set(),
        "unclassified": set(),
    }
    for raw in rows:
        cat = categories.get(raw.object_id) if raw.object_id else None
        obj = objs.get(raw.object_id) if raw.object_id else None
        conf = float(obj.ai_confidence) if obj and obj.ai_confidence is not None else None
        key: UUID | str = raw.object_id if raw.object_id else f"raw:{raw.id}"
        mailboxes = (
            boxes_by_object.get(raw.object_id, [])
            if raw.object_id
            else boxes.get(raw.id, [])
        )
        bucket = _confidence_bucket(
            raw,
            cat,
            conf,
            auto=auto,
            suggest=suggest,
            db=db,
            mailboxes=mailboxes,
            manual=bool(obj and obj.classifier_version == "manual"),
        )
        seen_conf[bucket].add(key)
        seen_cat[_category_bucket(raw, cat)].add(key)
    for k, s in seen_conf.items():
        counts[k] = len(s)
    for k, s in seen_cat.items():
        counts[k] = len(s)
    return {
        "counts": counts,
        "categories": list(assignable_categories(db)),
        "thresholds": {"auto": auto, "suggest": suggest},
    }


@router.get("", response_model=TriageItemPage)
def list_triage(
    tab: str = "pre_confirmed",
    page: int = Query(1, ge=1),
    page_size: int = Query(DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
    company: str | None = Query(None),
    keyword: str | None = Query(None),
    from_date: date | None = Query(None),
    to_date: date | None = Query(None),
    mailbox: list[str] | None = Query(None),
    owner: str | None = Query(None),
    due: str | None = Query(None),
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    del user  # auth gate only
    if tab not in CONFIDENCE_TABS | CATEGORY_TABS:
        raise HTTPException(
            400,
            "tab must be pre_confirmed, suggested, needs_review "
            "(or legacy classified/information/publications/unclassified)",
        )
    page = max(1, page)
    page_size = min(MAX_PAGE_SIZE, max(1, page_size))
    ws = parse_workspace_filters(
        company=company,
        keyword=keyword,
        from_date=from_date,
        to_date=to_date,
        mailbox=mailbox,
        owner=owner,
        due=due,
    )
    rows = _candidates(db, ws)
    categories = classification_categories_for(db, [r.object_id for r in rows if r.object_id])
    objs_all = _objects_by_id(db, [r.object_id for r in rows if r.object_id])
    boxes_all = _mailbox_map(db, [r.id for r in rows])
    boxes_by_object = mailboxes_by_object(rows, boxes_all)
    auto, suggest = _thresholds()
    if tab in CONFIDENCE_TABS:
        selected = [
            r
            for r in rows
            if _confidence_bucket(
                r,
                categories.get(r.object_id) if r.object_id else None,
                float(objs_all[r.object_id].ai_confidence)
                if r.object_id
                and r.object_id in objs_all
                and objs_all[r.object_id].ai_confidence is not None
                else None,
                auto=auto,
                suggest=suggest,
                db=db,
                mailboxes=(
                    boxes_by_object.get(r.object_id, [])
                    if r.object_id
                    else boxes_all.get(r.id, [])
                ),
                manual=bool(
                    r.object_id
                    and r.object_id in objs_all
                    and objs_all[r.object_id].classifier_version == "manual"
                ),
            )
            == tab
        ]
    else:
        selected = [
            r
            for r in rows
            if _category_bucket(r, categories.get(r.object_id) if r.object_id else None) == tab
        ]
    collapsed, related_counts = _collapse_by_object(selected)
    total = len(collapsed)
    start = (page - 1) * page_size
    page_rows = collapsed[start : start + page_size]
    boxes = _mailbox_map(db, [r.id for r in page_rows])
    objs = _objects_by_id(db, [r.object_id for r in page_rows if r.object_id])
    out: list[TriageItemOut] = []
    for r in page_rows:
        mailboxes = boxes.get(r.id, [])
        item = _serialize_triage_item(
            r,
            category=categories.get(r.object_id) if r.object_id else None,
            mailboxes=mailboxes,
            obj=objs.get(r.object_id) if r.object_id else None,
        )
        if r.object_id:
            item.related_email_count = related_counts.get(r.object_id, 1)
        out.append(item)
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
    from app.services.email_identity import recipients_from_raw

    to_emails, cc_emails = recipients_from_raw(raw)
    return TriageDetailOut(
        **base.model_dump(),
        to_emails=to_emails,
        cc_emails=cc_emails,
        body_text=strip_noise_footers(raw.body_text),
        body_html=strip_noise_footers(raw.body_html) or raw.body_html,
        attachments=_attachment_meta(raw),
    )


@router.post("/bulk-classify")
def bulk_classify(
    body: BulkClassifyIn,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    """Apply many manual classifications in one request (Triage batch Save)."""
    if not body.items:
        raise HTTPException(400, "No items to classify")
    if len(body.items) > 200:
        raise HTTPException(400, "At most 200 classifications per request")

    ok: list[dict] = []
    errors: list[dict] = []
    for item in body.items:
        raw = db.get(RawEmail, item.raw_email_id)
        if not raw:
            errors.append({"raw_email_id": str(item.raw_email_id), "error": "not_found"})
            continue
        try:
            with db.begin_nested():
                result = classify_raw_email(
                    db, raw, item.classification_category, changed_by=user.id
                )
                if item.owner_id is not None and not (
                    isinstance(result, dict) and result.get("status") == "ignored"
                ):
                    assignee = db.get(Assignee, item.owner_id)
                    if assignee is None or not assignee.is_active:
                        raise HTTPException(400, "Invalid or inactive assignee")
                    object_engine.change_owner(
                        db, result, item.owner_id, changed_by=user.id
                    )
                if isinstance(result, dict) and result.get("status") == "ignored":
                    ok.append(
                        {
                            "raw_email_id": str(item.raw_email_id),
                            "status": "ignored",
                            "classification_category": "IGNORE",
                        }
                    )
                else:
                    category = (
                        item.classification_category.strip()
                        .upper()
                        .replace(" ", "_")
                        .replace("/", "_")
                    )
                    ok.append(
                        {
                            "raw_email_id": str(item.raw_email_id),
                            "status": "classified",
                            "object_id": str(result.id),
                            "object_code": result.code,
                            "classification_category": category,
                        }
                    )
        except HTTPException as exc:
            detail = exc.detail if isinstance(exc.detail, str) else str(exc.detail)
            errors.append({"raw_email_id": str(item.raw_email_id), "error": detail})
        except Exception as exc:
            errors.append({"raw_email_id": str(item.raw_email_id), "error": str(exc)})

    db.commit()
    return {
        "ok": True,
        "classified": len(ok),
        "failed": len(errors),
        "results": ok,
        "errors": errors,
    }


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
    result = classify_raw_email(db, raw, body.classification_category, changed_by=user.id)
    db.commit()
    category = body.classification_category.strip().upper().replace(" ", "_").replace("/", "_")
    if isinstance(result, dict) and result.get("status") == "ignored":
        return {"ok": True, **result}
    return {
        "ok": True,
        "object_id": str(result.id),
        "object_code": result.code,
        "object_type": result.object_type.value,
        "classification_category": category,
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
        # Same as manual IGNORE — drop email + chain from all operator flows.
        from app.services.manual_classify import apply_ignore

        result = apply_ignore(db, raw=raw, obj=obj, changed_by=user.id)
        db.commit()
        return {"ok": True, "action": "reject", **result}

    if body.owner_id is not None:
        from app.models.assignee import Assignee

        assignee = db.get(Assignee, body.owner_id)
        if not assignee or not assignee.is_active:
            raise HTTPException(400, "Invalid or inactive assignee")

    if body.create_organization_name:
        org = Organization(legal_name=body.create_organization_name.strip())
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
        siblings_cleared = _accept_object_triage_siblings(
            db, object_id=obj.id, except_raw_id=raw.id
        )
        if obj.status in (UniversalStatus.new, UniversalStatus.triage):
            object_engine.change_status(
                db,
                obj,
                UniversalStatus.assigned if obj.owner_id else UniversalStatus.triage,
                changed_by=user.id,
            )
        # Train masters: write sender domain/email/alias back on confirm (docs/06 §3).
        from app.services.entity_writeback import apply_triage_entity_writeback

        apply_triage_entity_writeback(
            db,
            organization_id=obj.organization_id,
            contact_id=obj.primary_contact_id,
            from_email=raw.from_email,
            entity_name=getattr(obj, "entity_name", None),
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
                changes={
                    "action": body.action,
                    "siblings_cleared": siblings_cleared,
                },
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
    """Accept high-confidence items. Writes activity + classification_feedback per item.

    Does not run entity writeback (unlike single accept) — bulk stays quiet on masters.
    """
    from app.core.config import get_settings

    accepted = 0
    auto_threshold = get_settings().ai_confidence_auto
    for rid in ids:
        raw = db.get(RawEmail, rid)
        if not raw or not raw.object_id:
            continue
        obj = db.get(BusinessObject, raw.object_id)
        if not obj or obj.ai_confidence is None or float(obj.ai_confidence) < auto_threshold:
            continue
        raw.triage_state = TriageState.accepted
        raw.processing_state = "linked"
        _accept_object_triage_siblings(db, object_id=obj.id, except_raw_id=raw.id)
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
                description="Triage bulk_accept",
                changes={"action": "bulk_accept"},
            )
        )
        accepted += 1
    db.commit()
    return {"accepted": accepted}
