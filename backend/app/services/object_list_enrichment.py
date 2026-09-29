"""Helpers to attach mailbox / latest-email / owner display fields to BOs."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.activity import RawEmail, RawEmailMailbox
from app.models.assignee import Assignee
from app.models.business_object import BusinessObject
from app.schemas.api import BusinessObjectOut
from app.services.assignees import local_part
from app.services.party_company import party_company_for_objects


def mailbox_and_latest_for_objects(
    db: Session, object_ids: list[UUID]
) -> tuple[dict[UUID, list[str]], dict[UUID, datetime | None]]:
    """All distinct mailboxes + max(received_at) per business object."""
    if not object_ids:
        return {}, {}

    latest_rows = db.execute(
        select(RawEmail.object_id, func.max(RawEmail.received_at))
        .where(RawEmail.object_id.in_(object_ids))
        .group_by(RawEmail.object_id)
    ).all()
    latest_map: dict[UUID, datetime | None] = {oid: ts for oid, ts in latest_rows}

    mailbox_rows = db.execute(
        select(RawEmail.object_id, RawEmailMailbox.mailbox)
        .join(RawEmailMailbox, RawEmailMailbox.raw_email_id == RawEmail.id)
        .where(RawEmail.object_id.in_(object_ids))
    ).all()

    mailbox_map: dict[UUID, list[str]] = {oid: [] for oid in object_ids}
    seen: dict[UUID, set[str]] = {oid: set() for oid in object_ids}
    for oid, mailbox in mailbox_rows:
        if not mailbox:
            continue
        label = local_part(mailbox)
        if label not in seen[oid]:
            seen[oid].add(label)
            mailbox_map[oid].append(label)
    for oid in mailbox_map:
        mailbox_map[oid].sort()

    # Fallback: first_mailbox on raw_email when no sighting rows
    missing = [oid for oid, boxes in mailbox_map.items() if not boxes]
    if missing:
        fb = db.execute(
            select(RawEmail.object_id, RawEmail.first_mailbox)
            .where(RawEmail.object_id.in_(missing), RawEmail.first_mailbox.is_not(None))
        ).all()
        for oid, mb in fb:
            if mb:
                label = local_part(mb)
                if label not in seen[oid]:
                    seen[oid].add(label)
                    mailbox_map[oid].append(label)
        for oid in missing:
            mailbox_map[oid].sort()

    return mailbox_map, latest_map


def assignees_by_id(db: Session, ids: list[UUID]) -> dict[UUID, Assignee]:
    if not ids:
        return {}
    rows = db.execute(select(Assignee).where(Assignee.id.in_(ids))).scalars().all()
    return {a.id: a for a in rows}


def enrich_business_object_out(
    db: Session,
    obj: BusinessObject,
    out: BusinessObjectOut,
    *,
    mailboxes: list[str] | None = None,
    latest_email_at: datetime | None = None,
    assignee: Assignee | None = None,
    set_latest: bool = False,
) -> BusinessObjectOut:
    if mailboxes is not None:
        out.mailboxes = mailboxes
    if set_latest:
        out.latest_email_at = latest_email_at
    if assignee is None and obj.owner_id:
        assignee = db.get(Assignee, obj.owner_id)
    if assignee:
        out.owner_name = assignee.name
        out.owner_email = assignee.email
        out.owner_label = assignee.label
    return out


def enrich_many(
    db: Session,
    rows: list[BusinessObject],
    outs: list[BusinessObjectOut],
) -> list[BusinessObjectOut]:
    ids = [r.id for r in rows]
    mailbox_map, latest_map = mailbox_and_latest_for_objects(db, ids)
    owner_ids = [r.owner_id for r in rows if r.owner_id]
    owners = assignees_by_id(db, owner_ids)
    parties = party_company_for_objects(db, ids)
    for row, out in zip(rows, outs):
        enrich_business_object_out(
            db,
            row,
            out,
            mailboxes=mailbox_map.get(row.id, []),
            latest_email_at=latest_map.get(row.id),
            assignee=owners.get(row.owner_id) if row.owner_id else None,
            set_latest=True,
        )
        primary, domains = parties.get(row.id, (None, []))
        out.party_company = primary
        out.party_domains = domains
    return outs
