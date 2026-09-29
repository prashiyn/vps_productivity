"""Workspace-wide list filters (Work / Triage / My Work).

Dimensions are AND'd. Keyword DSL: ``|`` = OR groups, ``+`` = AND terms within a group.
Date range matches if **any** linked raw_email.received_at falls in range.
Keyword searches BO fields plus raw subject and body_text.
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
from app.services.party_company import party_company_for_objects


@dataclass
class WorkspaceFilters:
    company: str | None = None
    keyword: str | None = None
    from_date: date | None = None
    to_date: date | None = None
    mailboxes: list[str] = field(default_factory=list)

    def active(self) -> bool:
        return bool(
            (self.company and self.company.strip())
            or (self.keyword and self.keyword.strip())
            or self.from_date
            or self.to_date
            or self.mailboxes
        )


def parse_keyword_dsl(keyword: str | None) -> list[list[str]]:
    """``titan | jewelry`` → [[titan],[jewelry]]; ``titan + jewelry`` → [[titan, jewelry]]."""
    if not keyword or not keyword.strip():
        return []
    groups: list[list[str]] = []
    for group in keyword.split("|"):
        terms = [t.strip() for t in group.split("+") if t.strip()]
        if terms:
            groups.append(terms)
    return groups


def parse_workspace_filters(
    *,
    company: str | None = None,
    keyword: str | None = None,
    from_date: date | None = None,
    to_date: date | None = None,
    mailbox: list[str] | None = None,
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
    )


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
    return or_(
        BusinessObject.title.ilike(pat),
        BusinessObject.code.ilike(pat),
        BusinessObject.ai_summary.ilike(pat),
        BusinessObject.next_action.ilike(pat),
        BusinessObject.entity_name.ilike(pat),
        BusinessObject.description.ilike(pat),
        email_hit,
    )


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


def apply_to_business_object_query(query, filters: WorkspaceFilters):
    """SQL filters for keyword / date / mailbox. Company applied separately in Python."""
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
        # Linked BO fields when object_id set
        exists(
            select(1).where(
                BusinessObject.id == RawEmail.object_id,
                or_(
                    BusinessObject.title.ilike(pat),
                    BusinessObject.code.ilike(pat),
                    BusinessObject.ai_summary.ilike(pat),
                    BusinessObject.next_action.ilike(pat),
                    BusinessObject.entity_name.ilike(pat),
                ),
            )
        ),
    )


def _keyword_predicate_raw(filters: WorkspaceFilters) -> ColumnElement | None:
    groups = parse_keyword_dsl(filters.keyword)
    if not groups:
        return None
    return or_(*[and_(*[_term_matches_raw(t) for t in group]) for group in groups])


def apply_to_raw_email_query(query, filters: WorkspaceFilters):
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
