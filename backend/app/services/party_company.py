"""Derive external company labels from email domains (for Work List)."""

from __future__ import annotations

from collections import Counter
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.activity import RawEmail
from app.models.identity import Organization
from app.services.email_identity import extract_address

INTERNAL_DOMAINS = frozenset({"vpstechnics.in"})

# Strip compound public suffixes before the final label.
_COMPOUND_TLDS = (
    ".co.in",
    ".com.au",
    ".co.uk",
    ".org.in",
    ".net.in",
    ".ac.in",
    ".gov.in",
    ".firm.in",
    ".gen.in",
    ".ind.in",
    ".com.br",
    ".co.za",
    ".com.sg",
    ".com.hk",
    ".co.jp",
)


def domain_from_email(email: str | None) -> str | None:
    if not email or "@" not in email:
        return None
    domain = email.rsplit("@", 1)[-1].strip().lower().strip(">")
    domain = domain.strip(".")
    return domain or None


def is_internal_domain(domain: str | None) -> bool:
    if not domain:
        return True
    d = domain.lower()
    return d in INTERNAL_DOMAINS or d.endswith(".vpstechnics.in")


def company_label_from_domain(domain: str) -> str:
    """hal-india.co.in → hal-india; google.com → google."""
    d = domain.lower().strip(".")
    for suffix in _COMPOUND_TLDS:
        if d.endswith(suffix) and len(d) > len(suffix):
            return d[: -len(suffix)]
    if "." in d:
        return d.rsplit(".", 1)[0]
    return d


def collect_addresses_from_raw(raw: RawEmail) -> list[str]:
    addrs: list[str] = []
    if raw.from_email:
        addrs.append(raw.from_email)
    addrs.extend(raw.to_emails or [])
    addrs.extend(raw.cc_emails or [])
    # Normalize via parseaddr when values look like "Name <addr>"
    out: list[str] = []
    for a in addrs:
        if not a:
            continue
        if "<" in a or " " in a:
            parsed = extract_address(a) or a
            out.append(parsed)
        else:
            out.append(a.strip().lower())
    return out


def external_company_labels_from_emails(emails: list[RawEmail]) -> list[str]:
    """Unique external domain labels, most common first."""
    counts: Counter[str] = Counter()
    for raw in emails:
        for addr in collect_addresses_from_raw(raw):
            domain = domain_from_email(addr)
            if is_internal_domain(domain):
                continue
            assert domain is not None
            label = company_label_from_domain(domain)
            if label:
                counts[label] += 1
    return [label for label, _ in counts.most_common()]


def party_company_for_objects(
    db: Session, object_ids: list[UUID]
) -> dict[UUID, tuple[str | None, list[str]]]:
    """Return (display_label, domain_labels) per object.

    Primary display is external email-domain label(s) with TLD stripped and
    vpstechnics.in excluded. Falls back to organization / entity_name when no
    external domains are present.
    """
    if not object_ids:
        return {}

    from app.models.business_object import BusinessObject

    bos = (
        db.execute(select(BusinessObject).where(BusinessObject.id.in_(object_ids)))
        .scalars()
        .all()
    )
    org_ids = [b.organization_id for b in bos if b.organization_id]
    orgs: dict[UUID, Organization] = {}
    if org_ids:
        for org in db.execute(select(Organization).where(Organization.id.in_(org_ids))).scalars():
            orgs[org.id] = org

    emails = (
        db.execute(select(RawEmail).where(RawEmail.object_id.in_(object_ids)))
        .scalars()
        .all()
    )
    by_obj: dict[UUID, list[RawEmail]] = {oid: [] for oid in object_ids}
    for raw in emails:
        if raw.object_id:
            by_obj.setdefault(raw.object_id, []).append(raw)

    result: dict[UUID, tuple[str | None, list[str]]] = {}
    for bo in bos:
        domain_labels = external_company_labels_from_emails(by_obj.get(bo.id, []))
        org = orgs.get(bo.organization_id) if bo.organization_id else None
        # Prefer human/AI entity name or linked org over raw mailbox domains
        # (domains like "gmail" are weak labels; editable entity_name wins).
        if bo.entity_name and bo.entity_name.strip():
            result[bo.id] = (bo.entity_name.strip(), domain_labels)
        elif org and org.legal_name:
            result[bo.id] = (org.legal_name.strip(), domain_labels)
        elif domain_labels:
            result[bo.id] = (", ".join(domain_labels[:3]), domain_labels)
        else:
            result[bo.id] = (None, [])
    return result
