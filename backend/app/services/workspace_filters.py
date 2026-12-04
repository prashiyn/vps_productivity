"""Workspace-wide list filters (Work / Triage / My Work).

Dimensions are AND'd. Keyword DSL:
  ``|`` or ``,`` = OR groups (e.g. ``RFQ-2026-00001, RFQ-2026-00002``)
  ``+`` = AND terms within a group
Date range matches if **any** linked raw_email.received_at falls in range.
Keyword: BO side uses ``search_tsv`` (+ code/next_action/entity_name ILIKE); email
subject/body stay ILIKE. Object ``code`` (Work List ID) is a first-class match.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timezone
from uuid import UUID

from sqlalchemy import and_, exists, func, or_, select
from sqlalchemy.orm import Session
from sqlalchemy.sql import ColumnElement

from app.models.activity import RawEmail, RawEmailMailbox
from app.models.business_object import BusinessObject
from app.services.assignees import local_part
from app.services.object_search import object_text_match
from app.services.party_company import party_company_for_objects


DUE_SCOPES = frozenset({"all", "unset", "set", "overdue"})


@dataclass
class WorkspaceFilters:
    company: str | None = None
    keyword: str | None = None
    from_date: date | None = None
    to_date: date | None = None
    mailboxes: list[str] = field(default_factory=list)
    # Owner: all | unassigned | <assignee uuid>. Due: all | unset | set | overdue.
    owner: str = "all"
    due: str = "all"

    def active(self) -> bool:
        return bool(
            (self.company and self.company.strip())
            or (self.keyword and self.keyword.strip())
            or self.from_date
            or self.to_date
            or self.mailboxes
            or self.owner not in ("", "all")
            or self.due not in ("", "all")
        )


def parse_keyword_dsl(keyword: str | None) -> list[list[str]]:
    """Parse keyword DSL into OR-of-AND groups.

    ``titan | jewelry`` → [[titan],[jewelry]]
    ``RFQ-2026-00001, RFQ-2026-00002`` → [[RFQ-2026-00001],[RFQ-2026-00002]]
    ``titan + jewelry`` → [[titan, jewelry]]
    """
    if not keyword or not keyword.strip():
        return []
    # Comma is OR (same as |) so Work List can paste multiple object codes.
    normalized = keyword.replace(",", "|")
    groups: list[list[str]] = []
    for group in normalized.split("|"):
        terms = [t.strip() for t in group.split("+") if t.strip()]
        if terms:
            groups.append(terms)
    return groups


def _normalize_due_scope(value: str | None) -> str:
    key = (value or "all").strip().lower()
    return key if key in DUE_SCOPES else "all"


def _normalize_owner_scope(value: str | None) -> str:
    """all | unassigned | assignee UUID. Legacy ``assigned`` becomes ``all``."""
    key = (value or "all").strip().lower()
    if not key or key in {"all", "assigned"}:
        return "all"
    if key == "unassigned":
        return "unassigned"
    try:
        return str(UUID(key))
    except (TypeError, ValueError):
        return "all"


def parse_workspace_filters(
    *,
    company: str | None = None,
    keyword: str | None = None,
    from_date: date | None = None,
    to_date: date | None = None,
    mailbox: list[str] | None = None,
    owner: str | None = None,
    due: str | None = None,
) -> WorkspaceFilters:
    boxes: list[str] = []
    for raw in mailbox or []:
        if not raw:
            continue
        for part in str(raw).split(","):
            part = part.strip()
            if part:
                boxes.append(part)
    # Dedupe preserving order
    seen: set[str] = set()
    uniq: list[str] = []
    for b in boxes:
        key = b.lower()
        if key not in seen:
            seen.add(key)
            uniq.append(b)
    return WorkspaceFilters(
        company=(company or "").strip() or None,
        keyword=(keyword or "").strip() or None,
        from_date=from_date,
        to_date=to_date,
        mailboxes=uniq,
        owner=_normalize_owner_scope(owner),
        due=_normalize_due_scope(due),
    )


def _owner_predicate_objects(filters: WorkspaceFilters) -> ColumnElement | None:
    if filters.owner == "unassigned":
        return BusinessObject.owner_id.is_(None)
    if filters.owner not in ("", "all"):
        try:
            return BusinessObject.owner_id == UUID(filters.owner)
        except (TypeError, ValueError):
            return None
    return None


def _due_predicate_objects(
    filters: WorkspaceFilters, *, now: datetime | None = None
) -> ColumnElement | None:
    if filters.due == "unset":
        return BusinessObject.due_at.is_(None)
    if filters.due == "set":
        return BusinessObject.due_at.is_not(None)
    if filters.due == "overdue":
        stamp = now or datetime.now(timezone.utc)
        return and_(BusinessObject.due_at.is_not(None), BusinessObject.due_at < stamp)
    return None


def _owner_due_exists_for_raw(
    filters: WorkspaceFilters, *, now: datetime | None = None
) -> ColumnElement | None:
    """Match linked object owner/due; unassigned/unset also keep emails with no object yet."""
    owner_pred = _owner_predicate_objects(filters)
    due_pred = _due_predicate_objects(filters, now=now)
    if owner_pred is None and due_pred is None:
        return None
    linked = [BusinessObject.id == RawEmail.object_id]
    if owner_pred is not None:
        linked.append(owner_pred)
    if due_pred is not None:
        linked.append(due_pred)
    hit = exists(select(1).where(*linked))
    allow_unlinked = filters.owner == "unassigned" or filters.due == "unset"
    # Specific owner UUID / due set|overdue must have a linked object.
    if allow_unlinked and filters.owner in ("", "all", "unassigned") and filters.due not in (
        "set",
        "overdue",
    ):
        return or_(RawEmail.object_id.is_(None), hit)
    return and_(RawEmail.object_id.is_not(None), hit)


def _day_start(d: date) -> datetime:
    return datetime.combine(d, time.min, tzinfo=timezone.utc)


def _day_end_exclusive(d: date) -> datetime:
    """Start of the day after ``d`` (UTC) for half-open range."""
    from datetime import timedelta

    return datetime.combine(d + timedelta(days=1), time.min, tzinfo=timezone.utc)


def _received_at_bounds(filters: WorkspaceFilters) -> tuple[datetime | None, datetime | None]:
    start = _day_start(filters.from_date) if filters.from_date else None
    if filters.to_date:
        end = _day_end_exclusive(filters.to_date)
    elif filters.from_date:
        # Open-ended to "today" when only from is set
        end = _day_end_exclusive(datetime.now(timezone.utc).date())
    else:
        end = None
    return start, end


def _mailbox_predicate(filters: WorkspaceFilters, mailbox_col) -> ColumnElement | None:
    if not filters.mailboxes:
        return None
    clauses = []
    for box in filters.mailboxes:
        lower = box.strip().lower()
        if not lower:
            continue
        if "@" in lower:
            clauses.append(func.lower(mailbox_col) == lower)
        else:
            clauses.append(func.lower(mailbox_col).like(f"{lower}@%"))
            clauses.append(func.lower(mailbox_col) == lower)
    if not clauses:
        return None
    return or_(*clauses)


def _term_matches_object(term: str) -> ColumnElement:
    pat = f"%{term}%"
    email_hit = exists(
        select(1).where(
            RawEmail.object_id == BusinessObject.id,
            or_(
                RawEmail.subject.ilike(pat),
                RawEmail.body_text.ilike(pat),
            ),
        )
    )
    return or_(object_text_match(term), email_hit)


def _keyword_predicate_objects(filters: WorkspaceFilters) -> ColumnElement | None:
    groups = parse_keyword_dsl(filters.keyword)
    if not groups:
        return None
    return or_(*[and_(*[_term_matches_object(t) for t in group]) for group in groups])


def _date_exists_for_object(filters: WorkspaceFilters) -> ColumnElement | None:
    start, end = _received_at_bounds(filters)
    if start is None and end is None:
        return None
    conds = [RawEmail.object_id == BusinessObject.id, RawEmail.received_at.is_not(None)]
    if start is not None:
        conds.append(RawEmail.received_at >= start)
    if end is not None:
        conds.append(RawEmail.received_at < end)
    return exists(select(1).where(*conds))


def _mailbox_exists_for_object(filters: WorkspaceFilters) -> ColumnElement | None:
    mb = _mailbox_predicate(filters, RawEmailMailbox.mailbox)
    if mb is None:
        return None
    return exists(
        select(1)
        .select_from(RawEmailMailbox)
        .join(RawEmail, RawEmail.id == RawEmailMailbox.raw_email_id)
        .where(RawEmail.object_id == BusinessObject.id, mb)
    )


def apply_to_business_object_query(
    query, filters: WorkspaceFilters, *, now: datetime | None = None
):
    """SQL filters for keyword / date / mailbox / owner / due. Company applied in Python."""
    if not filters.active():
        return query
    kw = _keyword_predicate_objects(filters)
    if kw is not None:
        query = query.where(kw)
    date_ex = _date_exists_for_object(filters)
    if date_ex is not None:
        query = query.where(date_ex)
    mb_ex = _mailbox_exists_for_object(filters)
    if mb_ex is not None:
        query = query.where(mb_ex)
    owner_pred = _owner_predicate_objects(filters)
    if owner_pred is not None:
        query = query.where(owner_pred)
    due_pred = _due_predicate_objects(filters, now=now)
    if due_pred is not None:
        query = query.where(due_pred)
    return query


def filter_objects_by_company(
    db: Session, rows: list[BusinessObject], company: str | None
) -> list[BusinessObject]:
    if not company or not company.strip():
        return rows
    needle = company.strip().lower()
    ids = [r.id for r in rows]
    parties = party_company_for_objects(db, ids)
    # Also match org legal_name / entity_name already inside party_company primary label
    out: list[BusinessObject] = []
    for r in rows:
        primary, domains = parties.get(r.id, (None, []))
        hay = " ".join(
            x for x in [primary, r.entity_name, *domains] if x
        ).lower()
        if needle in hay:
            out.append(r)
    return out


def _term_matches_raw(term: str) -> ColumnElement:
    pat = f"%{term}%"
    return or_(
        RawEmail.subject.ilike(pat),
        RawEmail.body_text.ilike(pat),
        # Linked BO fields when object_id set (FTS + code/…)
        exists(
            select(1).where(
                BusinessObject.id == RawEmail.object_id,
                object_text_match(term),
            )
        ),
    )


def _keyword_predicate_raw(filters: WorkspaceFilters) -> ColumnElement | None:
    groups = parse_keyword_dsl(filters.keyword)
    if not groups:
        return None
    return or_(*[and_(*[_term_matches_raw(t) for t in group]) for group in groups])


def apply_to_raw_email_query(
    query, filters: WorkspaceFilters, *, now: datetime | None = None
):
    if not filters.active():
        return query
    kw = _keyword_predicate_raw(filters)
    if kw is not None:
        query = query.where(kw)

    start, end = _received_at_bounds(filters)
    if start is not None or end is not None:
        conds = [RawEmail.received_at.is_not(None)]
        if start is not None:
            conds.append(RawEmail.received_at >= start)
        if end is not None:
            conds.append(RawEmail.received_at < end)
        query = query.where(and_(*conds))

    mb = _mailbox_predicate(filters, RawEmailMailbox.mailbox)
    if mb is not None:
        query = query.where(
            exists(
                select(1).where(
                    RawEmailMailbox.raw_email_id == RawEmail.id,
                    mb,
                )
            )
        )
    owner_due = _owner_due_exists_for_raw(filters, now=now)
    if owner_due is not None:
        query = query.where(owner_due)
    return query


def filter_raw_by_company(
    db: Session, rows: list[RawEmail], company: str | None
) -> list[RawEmail]:
    if not company or not company.strip():
        return rows
    needle = company.strip().lower()
    obj_ids = [r.object_id for r in rows if r.object_id]
    parties = party_company_for_objects(db, obj_ids)
    bos: dict[UUID, BusinessObject] = {}
    if obj_ids:
        for bo in db.execute(select(BusinessObject).where(BusinessObject.id.in_(obj_ids))).scalars():
            bos[bo.id] = bo
    out: list[RawEmail] = []
    for r in rows:
        if not r.object_id:
            continue
        primary, domains = parties.get(r.object_id, (None, []))
        bo = bos.get(r.object_id)
        hay = " ".join(
            x for x in [primary, bo.entity_name if bo else None, *domains] if x
        ).lower()
        if needle in hay:
            out.append(r)
    return out


def list_filter_mailboxes(db: Session) -> list[str]:
    """Configured GMAIL_MAILBOXES ∪ distinct ingested mailboxes."""
    from app.core.config import get_settings

    seen: set[str] = set()
    out: list[str] = []
    for m in get_settings().mailbox_list:
        key = m.strip().lower()
        if key and key not in seen:
            seen.add(key)
            out.append(m.strip())
    for row in db.execute(select(RawEmailMailbox.mailbox).distinct()).scalars():
        if not row:
            continue
        key = row.strip().lower()
        if key and key not in seen:
            seen.add(key)
            out.append(row.strip())
    out.sort(key=lambda e: (local_part(e).lower(), e.lower()))
    return out
