from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.security import CurrentUser, get_current_user
from app.models.activity import Activity, Commitment, RawEmail, RawEmailMailbox
from app.models.assignee import Assignee
from app.models.business_object import BusinessObject
from app.models.details import TaskDetails
from app.models.enums import ActivityType, ObjectType, SourceType, UniversalStatus
from app.schemas.api import (
    ActivityOut,
    BusinessObjectOut,
    BusinessObjectPage,
    BusinessObjectPatch,
    ClassifyIn,
    CommitmentConfirmIn,
    FollowUpIn,
    FollowUpPromoteIn,
    FollowUpScheduleIn,
    ObjectTagsIn,
    QuotationSentIn,
    TaskCreateIn,
    TaskPatchIn,
    TypeDetailsPatch,
)
from app.services import object_engine
from app.services.classification_label import classification_categories_for, follow_up_flags_for, tags_for
from app.services.email_body_clean import strip_noise_footers
from app.services.manual_classify import apply_manual_classification, normalize_category
from app.services.operator_labels import set_object_tags
from app.schemas.ai_contracts import WORK_LIST_TAB_ALIASES, WORK_LIST_TABS
from app.services.object_documents import documents_for_object, serialize_document
from app.services.object_list_enrichment import (
    assignees_by_id,
    enrich_many,
    mailbox_and_latest_for_objects,
)
from app.services.party_company import party_company_for_objects
from app.services.quotation_follow_up import is_quotations_object, mark_quotation_sent
from app.services.rbac import (
    assert_member_patch_allowed,
    apply_visibility_filter,
    is_manager,
    user_can_view_object,
)
from app.services.object_search import object_text_match
from app.services.work_views import apply_derived_preset
from app.services.workspace_filters import (
    apply_to_business_object_query,
    filter_objects_by_company,
    parse_workspace_filters,
)


DEFAULT_PAGE_SIZE = 100
MAX_PAGE_SIZE = 100

router = APIRouter(prefix="/api/objects", tags=["objects"])

DETAILS = object_engine.DETAILS_CLS

# Allowed Work List sort keys (multi-level via comma: latest_email_at:desc,inbox:asc)
_SORT_KEYS = {
    "latest_email_at",
    "inbox",
    "due_at",
    "code",
    "title",
    "status",
    "priority",
    "estimated_value",
    "updated_at",
    "owner",
    "company",
    "party_company",
}


def _serialize(
    obj: BusinessObject,
    category: str | None = None,
    *,
    is_follow_up: bool = False,
    tags: list[str] | None = None,
) -> BusinessObjectOut:
    out = BusinessObjectOut.model_validate(obj)
    out.classification_category = category or obj.primary_category
    out.summary_family = obj.summary_family
    tag_list = list(tags or [])
    out.tags = tag_list
    out.is_follow_up = is_follow_up or ("follow_up" in tag_list)
    return out


def _parse_sort(sort: str | None) -> list[tuple[str, bool]]:
    """Return [(key, descending), ...] — default latest_email_at desc."""
    if not sort or not sort.strip():
        return [("latest_email_at", True)]
    out: list[tuple[str, bool]] = []
    for part in sort.split(","):
        part = part.strip()
        if not part:
            continue
        if ":" in part:
            key, direction = part.split(":", 1)
        else:
            key, direction = part, "asc"
        key = key.strip()
        if key not in _SORT_KEYS:
            raise HTTPException(400, f"Invalid sort key: {key}")
        desc = direction.strip().lower() in {"desc", "descending", "-1", "d"}
        out.append((key, desc))
    return out or [("latest_email_at", True)]


def _sort_rows(
    rows: list[BusinessObject],
    specs: list[tuple[str, bool]],
    *,
    latest_map: dict[UUID, datetime | None],
    mailbox_map: dict[UUID, list[str]],
    owner_labels: dict[UUID, str],
    party_companies: dict[UUID, str],
) -> list[BusinessObject]:
    """Sort ORM rows using prefetched sort keys (before full enrich)."""
    result = list(rows)
    min_dt = datetime.min.replace(tzinfo=timezone.utc)
    for field, desc in reversed(specs):

        def single_key(row: BusinessObject, f=field):
            if f == "latest_email_at":
                return latest_map.get(row.id) or min_dt
            if f == "inbox":
                boxes = mailbox_map.get(row.id) or []
                return (boxes[0] if boxes else "").lower()
            if f == "due_at":
                return row.due_at or min_dt
            if f == "owner":
                if row.owner_id and row.owner_id in owner_labels:
                    return owner_labels[row.owner_id].lower()
                return ""
            if f == "company" or f == "party_company":
                return (party_companies.get(row.id) or "").lower()
            if f == "code":
                return row.code or ""
            if f == "title":
                return (row.title or "").lower()
            if f == "status":
                return row.status.value if row.status else ""
            if f == "priority":
                return row.priority.value if row.priority else ""
            if f == "estimated_value":
                return float(row.estimated_value) if row.estimated_value is not None else -1.0
            return row.updated_at or min_dt

        result.sort(key=single_key, reverse=desc)
    return result


def _clamp_page(page: int, page_size: int) -> tuple[int, int]:
    page = max(1, page)
    page_size = min(MAX_PAGE_SIZE, max(1, page_size))
    return page, page_size


@router.get("", response_model=BusinessObjectPage)
def list_objects(
    preset: str | None = None,
    q: str | None = None,
    object_type: str | None = None,
    category: str | None = None,
    sort: str | None = Query(
        None,
        description="Comma-separated keys, e.g. latest_email_at:desc,inbox:asc",
    ),
    page: int = Query(1, ge=1),
    page_size: int = Query(DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
    company: str | None = Query(None, description="Company contains (workspace filter)"),
    keyword: str | None = Query(None, description="Keyword DSL: | OR, + AND"),
    from_date: date | None = Query(None, description="Any email on/after this date"),
    to_date: date | None = Query(None, description="Any email on/before this date"),
    mailbox: list[str] | None = Query(None, description="Repeatable mailbox filter"),
    owner: str | None = Query(
        None, description="Owner scope: all | unassigned | <assignee uuid>"
    ),
    due: str | None = Query(
        None, description="Due scope: all | unset | set | overdue"
    ),
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    page, page_size = _clamp_page(page, page_size)
    ws = parse_workspace_filters(
        company=company,
        keyword=keyword,
        from_date=from_date,
        to_date=to_date,
        mailbox=mailbox,
        owner=owner,
        due=due,
    )
    query = apply_visibility_filter(select(BusinessObject), user, db)
    now = datetime.now(timezone.utc)
    preset_key = WORK_LIST_TAB_ALIASES.get(preset or "", preset)
    category_tab = preset_key if preset_key in WORK_LIST_TABS else None

    # Cancelled items live only on the Cancelled tab — keep them out of normal flow.
    if preset == "cancelled":
        query = query.where(BusinessObject.status == UniversalStatus.cancelled)
    else:
        query = query.where(BusinessObject.status != UniversalStatus.cancelled)

    # Shared CT / derived presets (overdue, new_rfqs, meetings_today, …).
    if preset and preset != "cancelled":
        derived = apply_derived_preset(query, preset, now)
        if derived is not None:
            query = derived
    if object_type:
        query = query.where(BusinessObject.object_type == ObjectType(object_type))
    if q:
        query = query.where(object_text_match(q))
    query = apply_to_business_object_query(query, ws, now=now)
    rows = list(db.execute(query).scalars().all())
    rows = filter_objects_by_company(db, rows, ws.company)
    categories = classification_categories_for(db, [r.id for r in rows])
    if category:
        wanted = category.strip().upper().replace(" ", "_")
        rows = [r for r in rows if categories.get(r.id) == wanted]
    if category_tab:
        allowed = set(WORK_LIST_TABS[category_tab])
        rows = [r for r in rows if categories.get(r.id) in allowed]
    if preset == "unclassified":
        rows = [r for r in rows if not categories.get(r.id) or categories.get(r.id) == "UNKNOWN"]

    specs = _parse_sort(sort)
    filtered_ids = [r.id for r in rows]
    need_mailbox = any(k in ("latest_email_at", "inbox") for k, _ in specs)
    need_owner = any(k == "owner" for k, _ in specs)
    need_party = any(k in ("company", "party_company") for k, _ in specs)

    mailbox_map: dict[UUID, list[str]] = {}
    latest_map: dict[UUID, datetime | None] = {}
    if need_mailbox and filtered_ids:
        mailbox_map, latest_map = mailbox_and_latest_for_objects(db, filtered_ids)

    owner_labels: dict[UUID, str] = {}
    if need_owner:
        owner_ids = [r.owner_id for r in rows if r.owner_id]
        for assignee in assignees_by_id(db, owner_ids).values():
            owner_labels[assignee.id] = assignee.label or assignee.name or ""

    party_companies: dict[UUID, str] = {}
    if need_party and filtered_ids:
        parties = party_company_for_objects(db, filtered_ids)
        party_companies = {oid: (primary or "") for oid, (primary, _) in parties.items()}

    rows = _sort_rows(
        rows,
        specs,
        latest_map=latest_map,
        mailbox_map=mailbox_map,
        owner_labels=owner_labels,
        party_companies=party_companies,
    )

    total = len(rows)
    start = (page - 1) * page_size
    page_rows = rows[start : start + page_size]
    follow_ups = follow_up_flags_for(db, [r.id for r in page_rows])
    tag_map = tags_for(db, [r.id for r in page_rows])
    outs = [
        _serialize(
            r,
            categories.get(r.id),
            is_follow_up=follow_ups.get(r.id, False),
            tags=tag_map.get(r.id, []),
        )
        for r in page_rows
    ]
    outs = enrich_many(db, page_rows, outs)
    return BusinessObjectPage(items=outs, total=total, page=page, page_size=page_size)

@router.get("/rollups/quotations")
def quotations_rollup(
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    query = apply_visibility_filter(
        select(func.coalesce(func.sum(BusinessObject.estimated_value), 0)).where(
            BusinessObject.object_type == ObjectType.rfq,
            BusinessObject.status.notin_(
                [UniversalStatus.completed, UniversalStatus.cancelled]
            ),
        ),
        user,
        db,
    )
    total = db.execute(query).scalar() or 0
    return {"estimated_value_sum": total, "currency": "INR"}


@router.get("/rollups/rfq-by-client")
def rfq_value_by_client_rollup(
    limit: int = 40,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    """Open RFQ pipeline value aggregated per client (for prioritization)."""
    del user
    from app.services.value_priority import rfq_value_by_client

    lim = max(1, min(limit, 100))
    return {"items": rfq_value_by_client(db, limit=lim), "currency": "INR"}


def _email_attachment_meta(raw: RawEmail) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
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


def _serialize_email_message(db: Session, raw: RawEmail) -> dict[str, Any]:
    from app.services.email_identity import recipients_from_raw

    boxes = (
        db.execute(
            select(RawEmailMailbox.mailbox).where(RawEmailMailbox.raw_email_id == raw.id)
        )
        .scalars()
        .all()
    )
    to_emails, cc_emails = recipients_from_raw(raw)
    return {
        "raw_email_id": raw.id,
        "subject": raw.subject,
        "from_email": raw.from_email,
        "to_emails": to_emails,
        "cc_emails": cc_emails,
        "received_at": raw.received_at,
        "body_text": strip_noise_footers(raw.body_text),
        "body_html": strip_noise_footers(raw.body_html) or raw.body_html,
        "mailboxes": list(boxes) or ([raw.first_mailbox] if raw.first_mailbox else []),
        "attachments": _email_attachment_meta(raw),
        "object_id": raw.object_id,
        "thread_id": raw.thread_id,
    }


def _object_email_chain(db: Session, object_id: UUID) -> list[RawEmail]:
    """Linked messages plus same RFC thread, oldest first."""
    linked = list(
        db.execute(
            select(RawEmail)
            .where(RawEmail.object_id == object_id)
            .order_by(RawEmail.received_at.asc().nullslast())
        )
        .scalars()
        .all()
    )
    thread_ids = {r.thread_id for r in linked if r.thread_id}
    by_id: dict[UUID, RawEmail] = {r.id: r for r in linked}

    if thread_ids:
        siblings = (
            db.execute(
                select(RawEmail)
                .where(RawEmail.thread_id.in_(list(thread_ids)))
                .order_by(RawEmail.received_at.asc().nullslast())
            )
            .scalars()
            .all()
        )
        for r in siblings:
            by_id.setdefault(r.id, r)

    return sorted(
        by_id.values(),
        key=lambda r: r.received_at or datetime.min.replace(tzinfo=timezone.utc),
    )


@router.get("/{object_id}/emails")
def list_object_emails(
    object_id: UUID,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    """Full email chain for a business object (linked messages + same RFC thread)."""
    obj = db.get(BusinessObject, object_id)
    if not obj or not user_can_view_object(db, user, obj):
        raise HTTPException(404, "Not found")

    messages = _object_email_chain(db, object_id)
    return {
        "object_id": object_id,
        "count": len(messages),
        "messages": [_serialize_email_message(db, r) for r in messages],
    }


@router.get("/{object_id}/emails/live")
def list_object_emails_live(
    object_id: UUID,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    """Re-fetch each chain message from Gmail for display (bodies/attachments live)."""
    from app.services.live_gmail import fetch_live_email

    obj = db.get(BusinessObject, object_id)
    if not obj or not user_can_view_object(db, user, obj):
        raise HTTPException(404, "Not found")

    chain = _object_email_chain(db, object_id)
    messages = [fetch_live_email(db, r.id) for r in chain]
    live_count = sum(1 for m in messages if m.get("live"))
    return {
        "object_id": object_id,
        "count": len(messages),
        "live_count": live_count,
        "messages": messages,
    }


@router.get("/{object_id}")
def get_object(
    object_id: UUID,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    obj = db.get(BusinessObject, object_id)
    if not obj or not user_can_view_object(db, user, obj):
        raise HTTPException(404, "Not found")
    details_cls = DETAILS.get(obj.object_type)
    details = db.get(details_cls, object_id) if details_cls else None
    activities = (
        db.execute(
            select(Activity)
            .where(Activity.object_id == object_id)
            .order_by(Activity.occurred_at.desc())
        )
        .scalars()
        .all()
    )
    # Hide bulk reclassify noise from the primary timeline (emails + human actions remain).
    activities = [
        a
        for a in activities
        if not (
            a.activity_type == ActivityType.ai_action
            and isinstance(a.ai_interpretation, dict)
            and a.ai_interpretation.get("reclassify")
        )
    ]
    documents = documents_for_object(db, object_id)
    detail_dict = {}
    if details:
        detail_dict = {
            c.name: getattr(details, c.name)
            for c in details.__table__.columns
            if c.name != "object_id"
        }
    thread_summary = None
    for act in activities:
        interp = act.ai_interpretation or {}
        if isinstance(interp, dict) and interp.get("thread_summary"):
            thread_summary = interp["thread_summary"]
            break

    tag_map = tags_for(db, [object_id])
    out = _serialize(
        obj,
        classification_categories_for(db, [object_id]).get(object_id),
        is_follow_up=follow_up_flags_for(db, [object_id]).get(object_id, False),
        tags=tag_map.get(object_id, []),
    )
    outs = enrich_many(db, [obj], [out])

    child_task_rows = db.execute(
        select(BusinessObject, TaskDetails)
        .join(TaskDetails, TaskDetails.object_id == BusinessObject.id)
        .where(TaskDetails.parent_object_id == object_id)
        .order_by(BusinessObject.due_at.asc().nullslast(), BusinessObject.created_at.asc())
    ).all()
    tasks_out = []
    for child, td in child_task_rows:
        tasks_out.append(
            {
                "id": str(child.id),
                "code": child.code,
                "title": child.title,
                "status": child.status.value if hasattr(child.status, "value") else str(child.status),
                "task_status": td.task_status.value
                if hasattr(td.task_status, "value")
                else str(td.task_status),
                "owner_id": str(child.owner_id) if child.owner_id else None,
                "due_at": child.due_at.isoformat() if child.due_at else None,
                "assignee_id": str(td.assignee_id) if td.assignee_id else None,
                "blocked_reason": td.blocked_reason,
            }
        )

    commitments = list(
        db.execute(
            select(Commitment)
            .where(Commitment.object_id == object_id)
            .order_by(Commitment.created_at.asc())
        ).scalars().all()
    )
    commitments_out = [
        {
            "id": str(c.id),
            "party": c.party.value if hasattr(c.party, "value") else str(c.party),
            "text": c.text,
            "due_at": c.due_at.isoformat() if c.due_at else None,
            "status": c.status,
        }
        for c in commitments
    ]

    what_happened = (obj.ai_summary or obj.description or obj.title or "").strip()

    from app.services.object_people import people_for_object

    return {
        "object": outs[0],
        "details": detail_dict,
        "activities": _activities_with_recipients(db, activities),
        "thread_summary": thread_summary,
        "documents": [serialize_document(d) for d in documents],
        "tasks": tasks_out,
        "commitments": commitments_out,
        "people": people_for_object(db, obj),
        "header": {
            "what_happened": what_happened,
            "what_is_happening": f"{obj.status.value} · {obj.priority.value}",
            "what_next": f"{obj.next_action or '—'} (due {obj.due_at or 'n/a'})",
        },
    }


def _header_get(headers: dict | None, *names: str) -> str | None:
    if not headers:
        return None
    lower = {str(k).lower(): v for k, v in headers.items()}
    for name in names:
        val = lower.get(name.lower())
        if val:
            return str(val)
    return None


def _activities_with_recipients(db: Session, activities: list[Activity]) -> list[ActivityOut]:
    """Attach To/Cc/Bcc (and From) from linked raw_email when source_ref is a raw id."""
    from app.services.email_identity import extract_address_list, recipients_from_raw

    raw_ids: list[UUID] = []
    for act in activities:
        if not act.source_ref:
            continue
        try:
            raw_ids.append(UUID(str(act.source_ref)))
        except ValueError:
            continue
    raw_map: dict[UUID, RawEmail] = {}
    if raw_ids:
        rows = db.execute(select(RawEmail).where(RawEmail.id.in_(raw_ids))).scalars().all()
        raw_map = {r.id: r for r in rows}

    out: list[ActivityOut] = []
    for act in activities:
        item = ActivityOut.model_validate(act)
        rid: UUID | None = None
        if act.source_ref:
            try:
                rid = UUID(str(act.source_ref))
            except ValueError:
                rid = None
        raw = raw_map.get(rid) if rid else None
        if raw is None:
            out.append(item)
            continue
        # Timeline date = when the email happened, not when we processed it.
        if raw.received_at is not None and act.activity_type in (
            ActivityType.email_received,
            ActivityType.email_sent,
        ):
            item.occurred_at = raw.received_at
        item.from_email = raw.from_email
        to_emails, cc_emails = recipients_from_raw(raw)
        item.to_emails = to_emails
        item.cc_emails = cc_emails
        bcc_header = _header_get(raw.raw_headers, "bcc", "Bcc")
        item.bcc_emails = extract_address_list(bcc_header) if bcc_header else []
        out.append(item)
    return out


@router.patch("/{object_id}", response_model=BusinessObjectOut)
def patch_object(
    object_id: UUID,
    body: BusinessObjectPatch,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    obj = db.get(BusinessObject, object_id)
    if not obj or not user_can_view_object(db, user, obj):
        raise HTTPException(404, "Not found")
    data = body.model_dump(exclude_unset=True)
    assert_member_patch_allowed(user, set(data.keys()))
    if "owner_id" in data and data["owner_id"] is not None:
        assignee = db.get(Assignee, data["owner_id"])
        if not assignee or not assignee.is_active:
            raise HTTPException(400, "Invalid or inactive assignee")
    if "party_company" in data:
        company = data.pop("party_company")
        data["entity_name"] = (str(company).strip() if company else None) or None
    # estimated_value goes through set_quoted_value (syncs RFQ quotation_value + priority).
    has_estimated = "estimated_value" in data
    estimated_value = data.pop("estimated_value", None) if has_estimated else None
    # Apply owner before status so a same-request status=triage cannot undo
    # the auto-promotion to assigned (Work List batch save can send both).
    field_order = [f for f in data if f != "status"] + (["status"] if "status" in data else [])
    for field in field_order:
        value = data[field]
        if field in {"owner_id", "status", "priority", "due_at", "next_action"}:
            object_engine.update_load_bearing_field(
                db, obj, field, value, changed_by=user.id, reason="api_patch"
            )
        elif field == "entity_name":
            obj.entity_name = value
            db.add(
                Activity(
                    object_id=obj.id,
                    user_id=user.id,
                    activity_type=ActivityType.note,
                    source_type_val=SourceType.manual,
                    description=f"Company name set to {value or '(cleared)'}",
                    ai_interpretation={"party_company_manual": True, "party_company": value},
                )
            )
        else:
            setattr(obj, field, value)
    if has_estimated and estimated_value is not None and str(estimated_value).strip() != "":
        from app.services.money_parse import parse_money_inr
        from app.services.value_priority import set_quoted_value

        parsed_val = parse_money_inr(estimated_value)
        if parsed_val is None:
            raise HTTPException(400, "Invalid estimated_value / quoted amount")
        set_quoted_value(
            db,
            obj,
            parsed_val,
            changed_by=user.id,
            reason="api_patch",
        )
    # Final guarantee: owning a triage/new item → assigned (wins over stale status in body).
    if data.get("owner_id") and obj.owner_id and obj.status in (
        UniversalStatus.new,
        UniversalStatus.triage,
    ):
        object_engine.change_status(
            db, obj, UniversalStatus.assigned, changed_by=user.id
        )
    db.commit()
    db.refresh(obj)
    tag_map = tags_for(db, [obj.id])
    out = _serialize(
        obj,
        classification_categories_for(db, [obj.id]).get(obj.id),
        is_follow_up=follow_up_flags_for(db, [obj.id]).get(obj.id, False),
        tags=tag_map.get(obj.id, []),
    )
    return enrich_many(db, [obj], [out])[0]


def _coerce_detail_value(col, value: Any) -> Any:
    """Best-effort coerce JSON patch values onto SQLAlchemy column types."""
    if value is None or value == "":
        return None
    col_type = col.type
    python_type = getattr(col_type, "python_type", None)
    if python_type is bool:
        if isinstance(value, bool):
            return value
        return str(value).strip().lower() in {"1", "true", "yes", "y", "on"}
    if python_type is int:
        return int(value)
    if python_type is float:
        return float(value)
    if python_type is Decimal or col_type.__class__.__name__ == "Numeric":
        return Decimal(str(value))
    if python_type is datetime or col_type.__class__.__name__ in {"DateTime", "TIMESTAMP"}:
        if isinstance(value, datetime):
            return value
        text = str(value).strip()
        if len(text) == 10:
            text = text + "T00:00:00+00:00"
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    if python_type is date or col_type.__class__.__name__ == "Date":
        if isinstance(value, date) and not isinstance(value, datetime):
            return value
        text = str(value).strip()[:10]
        return date.fromisoformat(text)
    if col_type.__class__.__name__ in {"JSONB", "JSON"} or python_type is list:
        if isinstance(value, list):
            return value
        if isinstance(value, str):
            text = value.strip()
            if not text:
                return []
            if text.startswith("["):
                import json

                return json.loads(text)
            return [line.strip() for line in text.splitlines() if line.strip()]
        return value
    if python_type is UUID or col_type.__class__.__name__ == "UUID":
        return UUID(str(value)) if value else None
    return value


@router.patch("/{object_id}/details")
def patch_type_details(
    object_id: UUID,
    body: TypeDetailsPatch,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    obj = db.get(BusinessObject, object_id)
    if not obj or not user_can_view_object(db, user, obj):
        raise HTTPException(404, "Not found")
    details_cls = DETAILS.get(obj.object_type)
    if not details_cls:
        raise HTTPException(400, "No type details for this object type")
    details = db.get(details_cls, object_id)
    if details is None:
        details = details_cls(object_id=object_id)
        db.add(details)
        db.flush()

    allowed = {c.name for c in details.__table__.columns if c.name != "object_id"}
    changed: dict[str, Any] = {}
    for key, raw in (body.fields or {}).items():
        if key not in allowed:
            continue
        col = details.__table__.columns[key]
        try:
            new_val = _coerce_detail_value(col, raw)
        except Exception as exc:
            raise HTTPException(400, f"Invalid value for {key}: {exc}") from exc
        old_val = getattr(details, key)
        if old_val != new_val:
            setattr(details, key, new_val)
            changed[key] = {"old": _jsonable(old_val), "new": _jsonable(new_val)}

    if changed:
        db.add(
            Activity(
                object_id=obj.id,
                user_id=user.id,
                activity_type=ActivityType.note,
                source_type_val=SourceType.system,
                description="Type details updated",
                changes={"fields": changed},
            )
        )
        object_engine.write_audit(
            db,
            entity="type_details",
            entity_id=obj.id,
            field="details",
            old=None,
            new=changed,
            changed_by=user.id,
            reason="api_patch_details",
        )
    db.commit()
    db.refresh(details)
    return {
        c.name: getattr(details, c.name)
        for c in details.__table__.columns
        if c.name != "object_id"
    }


def _jsonable(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, UUID):
        return str(value)
    return value


@router.post("/{object_id}/classify")
def classify_object(
    object_id: UUID,
    body: ClassifyIn,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    if not is_manager(user):
        raise HTTPException(403, "Members cannot change classification")
    obj = db.get(BusinessObject, object_id)
    if not obj or not user_can_view_object(db, user, obj):
        raise HTTPException(404, "Not found")
    category = normalize_category(body.classification_category)
    result = apply_manual_classification(db, obj, category, changed_by=user.id)
    db.commit()
    if isinstance(result, dict) and result.get("status") == "ignored":
        return {"ok": True, **result}
    db.refresh(obj)
    tag_map = tags_for(db, [obj.id])
    return _serialize(
        obj,
        classification_categories_for(db, [obj.id]).get(obj.id),
        is_follow_up=follow_up_flags_for(db, [obj.id]).get(obj.id, False),
        tags=tag_map.get(obj.id, []),
    )


@router.put("/{object_id}/tags", response_model=BusinessObjectOut)
def set_tags(
    object_id: UUID,
    body: ObjectTagsIn,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    if not is_manager(user):
        raise HTTPException(403, "Members cannot change tags")
    obj = db.get(BusinessObject, object_id)
    if not obj or not user_can_view_object(db, user, obj):
        raise HTTPException(404, "Not found")
    before = set(tags_for(db, [obj.id]).get(obj.id, []))
    keys = set_object_tags(db, obj.id, body.tag_keys, changed_by=user.id)
    if ("follow_up" in before) != ("follow_up" in keys):
        from app.services.thread_phase2 import sync_dated_follow_up

        sync_dated_follow_up(db, obj, enabled="follow_up" in keys, changed_by=user.id)
    db.add(
        Activity(
            object_id=obj.id,
            user_id=user.id,
            activity_type=ActivityType.note,
            source_type_val=SourceType.manual,
            description=f"Tags set to: {', '.join(keys) if keys else '(none)'}",
            ai_interpretation={
                "tags": keys,
                "reason": "manual",
                # Clears / sets legacy follow_up so un-tag sticks after older activities.
                "tag_update": {"follow_up": "follow_up" in keys},
            },
        )
    )
    db.commit()
    db.refresh(obj)
    return _serialize(
        obj,
        classification_categories_for(db, [obj.id]).get(obj.id),
        is_follow_up="follow_up" in keys,
        tags=keys,
    )


@router.post("/{object_id}/follow-up", response_model=BusinessObjectOut)
def set_follow_up(
    object_id: UUID,
    body: FollowUpIn,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    """Back-compat toggle for the follow_up tag. Clearing the tag clears the dated follow-up."""
    if not is_manager(user):
        raise HTTPException(403, "Members cannot change follow-up tags")
    obj = db.get(BusinessObject, object_id)
    if not obj or not user_can_view_object(db, user, obj):
        raise HTTPException(404, "Not found")
    from app.services.quotation_follow_up import set_follow_up_tag

    set_follow_up_tag(
        db,
        obj,
        enabled=body.enabled,
        reason="manual",
        changed_by=user.id,
        source=SourceType.manual,
    )
    keys = tags_for(db, [obj.id]).get(obj.id, [])
    db.commit()
    db.refresh(obj)
    return _serialize(
        obj,
        classification_categories_for(db, [obj.id]).get(obj.id),
        is_follow_up=body.enabled,
        tags=keys,
    )


@router.post("/{object_id}/quotation-sent", response_model=BusinessObjectOut)
def mark_quotation_sent_endpoint(
    object_id: UUID,
    body: QuotationSentIn | None = None,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    """Mark RFQ / Quotations quotation as sent → waiting_external."""
    if not is_manager(user):
        raise HTTPException(403, "Members cannot mark quotation sent")
    obj = db.get(BusinessObject, object_id)
    if not obj or not user_can_view_object(db, user, obj):
        raise HTTPException(404, "Not found")
    if not is_quotations_object(db, obj):
        raise HTTPException(400, "Quotation sent applies only to RFQ / Quotations objects")
    body = body or QuotationSentIn()
    ok = mark_quotation_sent(
        db,
        obj,
        sent_at=body.sent_at,
        source="manual",
        changed_by=user.id,
    )
    if not ok:
        raise HTTPException(400, "Quotation sent applies only to RFQ / Quotations objects")
    db.commit()
    db.refresh(obj)
    tag_map = tags_for(db, [obj.id])
    out = _serialize(
        obj,
        classification_categories_for(db, [obj.id]).get(obj.id),
        is_follow_up=follow_up_flags_for(db, [obj.id]).get(obj.id, False),
        tags=tag_map.get(obj.id, []),
    )
    return enrich_many(db, [obj], [out])[0]
