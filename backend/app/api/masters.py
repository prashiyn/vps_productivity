from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.security import CurrentUser, UserRole, get_current_user, require_roles
from app.models.activity import RoutingRule
from app.models.assignee import Assignee
from app.models.enums import ObjectType, Priority
from app.models.identity import AppUser, Contact, Organization, Team, TeamMember
from app.schemas.api import (
    AssigneeIn,
    AssigneeOut,
    ContactIn,
    ContactOut,
    OrganizationIn,
    OrganizationOut,
    RoutingRuleIn,
)
from app.services.assignees import list_active_assignees, local_part, sync_mailbox_assignees

router = APIRouter(prefix="/api/admin", tags=["admin"])


@router.get("/organizations", response_model=list[OrganizationOut])
def list_orgs(db: Session = Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    return db.execute(select(Organization).order_by(Organization.legal_name)).scalars().all()


@router.post("/organizations", response_model=OrganizationOut)
def create_org(
    body: OrganizationIn,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(require_roles(UserRole.admin, UserRole.manager)),
):
    org = Organization(**body.model_dump())
    db.add(org)
    db.commit()
    db.refresh(org)
    return org


@router.patch("/organizations/{org_id}", response_model=OrganizationOut)
def update_org(
    org_id: UUID,
    body: OrganizationIn,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(require_roles(UserRole.admin, UserRole.manager)),
):
    org = db.get(Organization, org_id)
    if not org:
        raise HTTPException(404)
    for k, v in body.model_dump().items():
        setattr(org, k, v)
    db.commit()
    db.refresh(org)
    return org


@router.post("/organizations/{keep_id}/merge/{drop_id}")
def merge_orgs(
    keep_id: UUID,
    drop_id: UUID,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(require_roles(UserRole.admin, UserRole.manager)),
):
    keep = db.get(Organization, keep_id)
    drop = db.get(Organization, drop_id)
    if not keep or not drop:
        raise HTTPException(404)
    aliases = list(set((keep.aliases or []) + (drop.aliases or []) + [drop.legal_name]))
    domains = list(set((keep.email_domains or []) + (drop.email_domains or [])))
    keep.aliases = aliases
    keep.email_domains = domains
    from app.models.business_object import BusinessObject

    for obj in db.execute(select(BusinessObject).where(BusinessObject.organization_id == drop_id)).scalars():
        obj.organization_id = keep_id
    for c in db.execute(select(Contact).where(Contact.organization_id == drop_id)).scalars():
        c.organization_id = keep_id
    db.delete(drop)
    db.commit()
    return {"ok": True, "kept": str(keep_id)}


@router.get("/contacts", response_model=list[ContactOut])
def list_contacts(db: Session = Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    return db.execute(select(Contact).order_by(Contact.full_name)).scalars().all()


@router.post("/contacts", response_model=ContactOut)
def create_contact(
    body: ContactIn,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(require_roles(UserRole.admin, UserRole.manager)),
):
    c = Contact(**body.model_dump())
    db.add(c)
    db.commit()
    db.refresh(c)
    return c


@router.get("/users")
def list_users(db: Session = Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    rows = db.execute(select(AppUser).order_by(AppUser.full_name)).scalars().all()
    return [
        {"id": u.id, "email": u.email, "full_name": u.full_name, "role": u.role.value, "is_active": u.is_active}
        for u in rows
    ]


def _assignee_out(a: Assignee) -> AssigneeOut:
    return AssigneeOut(
        id=a.id,
        name=a.name,
        email=a.email,
        source=a.source,
        is_active=a.is_active,
        label=a.label,
        local_part=a.local_part,
    )


@router.get("/assignees", response_model=list[AssigneeOut])
def list_assignees(
    include_inactive: bool = False,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    """Assignable owners: scraped mailbox local-parts + Admin-managed people."""
    if include_inactive:
        sync_mailbox_assignees(db)
        db.commit()
        rows = db.execute(
            select(Assignee).order_by(Assignee.source.asc(), Assignee.name.asc())
        ).scalars().all()
    else:
        rows = list_active_assignees(db, sync=True)
    return [_assignee_out(a) for a in rows]


@router.post("/assignees", response_model=AssigneeOut)
def create_assignee(
    body: AssigneeIn,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    """Create or update an assignable owner.

    If the email already exists (e.g. seeded from GMAIL_MAILBOXES), update the
    display name / active flag instead of returning 409 — Admin and mailbox
    lists share one assignee row per address.
    """
    email = body.email.strip().lower()
    if "@" not in email:
        raise HTTPException(400, "email must be a full address")
    existing = db.execute(
        select(Assignee).where(func.lower(Assignee.email) == email)
    ).scalar_one_or_none()
    if existing:
        existing.email = email
        existing.name = body.name.strip() or existing.name or local_part(email)
        existing.is_active = body.is_active
        # Admin explicitly managing this person — keep/promote to manual so the
        # display name is preserved on later mailbox syncs.
        if existing.source == "mailbox":
            existing.source = "manual"
        db.commit()
        db.refresh(existing)
        return _assignee_out(existing)
    a = Assignee(
        name=body.name.strip() or local_part(email),
        email=email,
        source="manual",
        is_active=body.is_active,
    )
    db.add(a)
    db.commit()
    db.refresh(a)
    return _assignee_out(a)


@router.patch("/assignees/{assignee_id}", response_model=AssigneeOut)
def update_assignee(
    assignee_id: UUID,
    body: AssigneeIn,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    a = db.get(Assignee, assignee_id)
    if not a:
        raise HTTPException(404)
    email = body.email.strip().lower()
    if "@" not in email:
        raise HTTPException(400, "email must be a full address")
    clash = db.execute(
        select(Assignee).where(Assignee.email == email, Assignee.id != assignee_id)
    ).scalar_one_or_none()
    if clash:
        raise HTTPException(409, "Another assignee already uses this email")
    a.name = body.name.strip() or local_part(email)
    a.email = email
    a.is_active = body.is_active
    db.commit()
    db.refresh(a)
    return _assignee_out(a)


@router.delete("/assignees/{assignee_id}")
def deactivate_assignee(
    assignee_id: UUID,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    a = db.get(Assignee, assignee_id)
    if not a:
        raise HTTPException(404)
    a.is_active = False
    db.commit()
    return {"ok": True, "id": str(assignee_id)}


@router.get("/teams")
def list_teams(db: Session = Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    rows = db.execute(select(Team)).scalars().all()
    return [{"id": t.id, "name": t.name, "lead_user_id": t.lead_user_id} for t in rows]


@router.get("/routing-rules")
def list_rules(db: Session = Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    rows = db.execute(select(RoutingRule)).scalars().all()
    return [
        {
            "id": r.id,
            "name": r.name,
            "match_type": r.match_type.value if r.match_type else None,
            "match_keywords": r.match_keywords,
            "match_domain": r.match_domain,
            "set_owner_id": r.set_owner_id,
            "set_priority": r.set_priority.value if r.set_priority else None,
            "is_active": r.is_active,
        }
        for r in rows
    ]


@router.post("/routing-rules")
def create_rule(
    body: RoutingRuleIn,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(require_roles(UserRole.admin, UserRole.manager)),
):
    rule = RoutingRule(
        name=body.name,
        match_type=ObjectType(body.match_type) if body.match_type else None,
        match_keywords=body.match_keywords,
        match_domain=body.match_domain,
        set_owner_id=body.set_owner_id,
        set_team_id=body.set_team_id,
        set_priority=Priority(body.set_priority) if body.set_priority else None,
        is_active=body.is_active,
    )
    db.add(rule)
    db.commit()
    db.refresh(rule)
    return {"id": rule.id}


@router.get("/ingest-config")
def ingest_config(
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(require_roles(UserRole.admin)),
):
    from app.core.config import get_settings

    s = get_settings()
    return {
        "mailboxes": s.mailbox_list,
        "poll_interval_seconds": s.gmail_poll_interval_seconds,
        "bootstrap_query": s.gmail_bootstrap_query,
        "credentials_path": s.gmail_credentials_path,
    }
