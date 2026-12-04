"""Write sender domain / email / alias back to masters on Triage confirm (docs/06 §3)."""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.models.identity import Contact, Organization
from app.services.entity_resolution import extract_domain, normalize_email


def write_back_org_from_sender(
    db: Session,
    org: Organization,
    *,
    from_email: str | None,
    entity_name: str | None = None,
) -> Organization:
    """Append sender domain (+ optional alias) so future domain matching succeeds."""
    domain = extract_domain(from_email)
    domains = list(org.email_domains or [])
    if domain and domain not in {d.lower() for d in domains if isinstance(d, str)}:
        domains.append(domain)
        org.email_domains = domains

    aliases = list(org.aliases or [])
    name = (entity_name or "").strip()
    if name and name.lower() != (org.legal_name or "").lower():
        if name.lower() not in {a.lower() for a in aliases if isinstance(a, str)}:
            aliases.append(name)
            org.aliases = aliases
    db.add(org)
    return org


def write_back_contact_from_sender(
    db: Session,
    contact: Contact,
    *,
    from_email: str | None,
) -> Contact:
    """Append sender email to contact.email_addresses."""
    email = normalize_email(from_email)
    if not email:
        return contact
    addrs = list(contact.email_addresses or [])
    if email not in {a.lower() for a in addrs if isinstance(a, str)}:
        addrs.append(email)
        contact.email_addresses = addrs
        db.add(contact)
    return contact


def apply_triage_entity_writeback(
    db: Session,
    *,
    organization_id,
    contact_id=None,
    from_email: str | None,
    entity_name: str | None = None,
) -> None:
    """On Triage accept/edit: train masters from the confirmed link."""
    if organization_id is not None:
        org = db.get(Organization, organization_id)
        if org is not None:
            write_back_org_from_sender(
                db, org, from_email=from_email, entity_name=entity_name
            )
    if contact_id is not None:
        contact = db.get(Contact, contact_id)
        if contact is not None:
            write_back_contact_from_sender(db, contact, from_email=from_email)
