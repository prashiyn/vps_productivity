"""Display-only People for a Business Thread (docs/02 Screen 3).

Built from organization / primary contact / owner plus email participants on
linked raw_emails. No LLM. External (customer) side excludes vpstechnics.in;
internal addresses land on the VPS side.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.activity import RawEmail
from app.models.assignee import Assignee
from app.models.business_object import BusinessObject
from app.models.identity import Contact, Organization
from app.services.email_identity import extract_address
from app.services.party_company import domain_from_email, is_internal_domain


def _norm_email(raw: str | None) -> str | None:
    addr = extract_address(raw) if raw else None
    if not addr:
        return None
    return addr.strip().lower() or None


def people_for_object(db: Session, obj: BusinessObject) -> dict[str, Any]:
    """Return customer_side / vps_side person cards for the Thread UI."""
    customer: dict[str, dict[str, Any]] = {}
    vps: dict[str, dict[str, Any]] = {}

    def add_customer(*, email: str | None = None, name: str | None = None, role: str, source: str):
        key = (email or name or "").strip().lower()
        if not key:
            return
        if email and is_internal_domain(domain_from_email(email)):
            add_vps(email=email, name=name, role=role, source=source)
            return
        row = customer.get(key) or {
            "email": email,
            "name": name,
            "role": role,
            "sources": [],
        }
        if name and not row.get("name"):
            row["name"] = name
        if email and not row.get("email"):
            row["email"] = email
        if role and (not row.get("role") or row["role"] == "participant"):
            row["role"] = role
        srcs = list(row.get("sources") or [])
        if source not in srcs:
            srcs.append(source)
        row["sources"] = srcs
        customer[key] = row

    def add_vps(*, email: str | None = None, name: str | None = None, role: str, source: str):
        key = (email or name or "").strip().lower()
        if not key:
            return
        row = vps.get(key) or {
            "email": email,
            "name": name,
            "role": role,
            "sources": [],
        }
        if name and not row.get("name"):
            row["name"] = name
        if email and not row.get("email"):
            row["email"] = email
        if role and (not row.get("role") or row["role"] == "participant"):
            row["role"] = role
        srcs = list(row.get("sources") or [])
        if source not in srcs:
            srcs.append(source)
        row["sources"] = srcs
        vps[key] = row

    org = db.get(Organization, obj.organization_id) if obj.organization_id else None
    contact = db.get(Contact, obj.primary_contact_id) if obj.primary_contact_id else None
    owner = db.get(Assignee, obj.owner_id) if obj.owner_id else None

    if org:
        add_customer(
            name=org.legal_name,
            role="organization",
            source="master",
        )
    if contact:
        emails = list(contact.email_addresses or [])
        primary = _norm_email(emails[0]) if emails else None
        add_customer(
            email=primary,
            name=contact.full_name,
            role="primary_contact",
            source="master",
        )
    if owner:
        add_vps(
            email=_norm_email(owner.email),
            name=owner.label or owner.name,
            role="owner",
            source="master",
        )

    emails = list(
        db.execute(
            select(RawEmail).where(RawEmail.object_id == obj.id).order_by(RawEmail.received_at.asc())
        ).scalars().all()
    )
    for raw in emails:
        fr = _norm_email(raw.from_email)
        if fr:
            add_customer(email=fr, role="from", source="email")
        for addr in list(raw.to_emails or []) + list(raw.cc_emails or []):
            e = _norm_email(addr if isinstance(addr, str) else str(addr))
            if not e:
                continue
            add_customer(email=e, role="participant", source="email")

    return {
        "organization": (
            {"id": str(org.id), "legal_name": org.legal_name} if org else None
        ),
        "customer_side": sorted(
            customer.values(),
            key=lambda p: (0 if p.get("role") == "organization" else 1, (p.get("name") or p.get("email") or "")),
        ),
        "vps_side": sorted(
            vps.values(),
            key=lambda p: (0 if p.get("role") == "owner" else 1, (p.get("name") or p.get("email") or "")),
        ),
    }
