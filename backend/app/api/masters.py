from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.security import CurrentUser, UserRole, get_current_user, require_roles
from app.models.activity import ClassificationRule, OwnerAssignmentRule, RoutingRule
from app.models.assignee import Assignee
from app.models.enums import ObjectType, OrgType, Priority, UserRole as ModelUserRole
from app.models.identity import AppUser, Contact, Organization, Team, TeamMember
from app.models.operator_label import OperatorLabel
from app.schemas.ai_contracts import CLASSIFICATION_CATEGORIES
from app.schemas.api import (
    AppUserIn,
    AppUserOut,
    AssigneeIn,
    AssigneeOut,
    AtRiskConfigIn,
    AtRiskConfigOut,
    ClassificationRuleIn,
    ClassificationRuleOut,
    ClassificationRulePatch,
    OwnerAssignmentRuleIn,
    OwnerAssignmentRuleOut,
    OwnerAssignmentRulePatch,
    ValuePriorityConfigIn,
    ValuePriorityConfigOut,
    ContactIn,
    ContactOut,
    IngestConfigOut,
    ObjectTypeOptionOut,
    ObjectTypesOut,
    OperatorLabelIn,
    OperatorLabelOut,
    OperatorLabelPatch,
    OrganizationIn,
    OrganizationOut,
    RoutingRuleIn,
    RoutingRuleOut,
    RoutingRulePatch,
    TeamIn,
    TeamMembersIn,
    TeamOut,
)
from app.services import operator_labels as label_svc
from app.services.assignees import list_active_assignees, local_part, sync_mailbox_assignees

router = APIRouter(prefix="/api/admin", tags=["admin"])

_manage = require_roles(UserRole.admin, UserRole.manager)


def _org_type(value: str | None) -> OrgType:
    raw = (value or "customer").strip().lower()
    try:
        return OrgType(raw)
    except ValueError as exc:
        raise HTTPException(400, f"Invalid org_type: {value}") from exc


def _user_role(value: str | None) -> ModelUserRole:
    raw = (value or "member").strip().lower()
    try:
        return ModelUserRole(raw)
    except ValueError as exc:
        raise HTTPException(400, f"Invalid role: {value}") from exc


# --- Organizations ---


@router.get("/organizations", response_model=list[OrganizationOut])
def list_orgs(db: Session = Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    del user
    return db.execute(select(Organization).order_by(Organization.legal_name)).scalars().all()


@router.post("/organizations", response_model=OrganizationOut)
def create_org(
    body: OrganizationIn,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(_manage),
):
    del user
    data = body.model_dump()
    data["org_type"] = _org_type(data.pop("org_type", None))
    data["aliases"] = [a.strip() for a in (data.get("aliases") or []) if a and str(a).strip()]
    data["email_domains"] = [
        d.strip().lower() for d in (data.get("email_domains") or []) if d and str(d).strip()
    ]
    org = Organization(**data)
    db.add(org)
    db.commit()
    db.refresh(org)
    return org


@router.patch("/organizations/{org_id}", response_model=OrganizationOut)
def update_org(
    org_id: UUID,
    body: OrganizationIn,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(_manage),
):
    del user
    org = db.get(Organization, org_id)
    if not org:
        raise HTTPException(404, "Not found")
    data = body.model_dump()
    org.legal_name = data["legal_name"]
    org.org_type = _org_type(data.get("org_type"))
    org.aliases = [a.strip() for a in (data.get("aliases") or []) if a and str(a).strip()]
    org.email_domains = [
        d.strip().lower() for d in (data.get("email_domains") or []) if d and str(d).strip()
    ]
    org.industry = data.get("industry")
    org.location = data.get("location")
    db.commit()
    db.refresh(org)
    return org


@router.post("/organizations/{keep_id}/merge/{drop_id}")
def merge_orgs(
    keep_id: UUID,
    drop_id: UUID,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(_manage),
):
    del user
    if keep_id == drop_id:
        raise HTTPException(400, "Cannot merge an organization into itself")
    keep = db.get(Organization, keep_id)
    drop = db.get(Organization, drop_id)
    if not keep or not drop:
        raise HTTPException(404, "Not found")
    aliases = list(
        {
            *(a for a in (keep.aliases or []) if a),
            *(a for a in (drop.aliases or []) if a),
            drop.legal_name,
        }
    )
    domains = list(
        {
            *(d.lower() for d in (keep.email_domains or []) if d),
            *(d.lower() for d in (drop.email_domains or []) if d),
        }
    )
    keep.aliases = aliases
    keep.email_domains = domains
    from app.models.business_object import BusinessObject

    for obj in db.execute(
        select(BusinessObject).where(BusinessObject.organization_id == drop_id)
    ).scalars():
        obj.organization_id = keep_id
    for c in db.execute(select(Contact).where(Contact.organization_id == drop_id)).scalars():
        c.organization_id = keep_id
    db.delete(drop)
    db.commit()
    return {"ok": True, "kept": str(keep_id), "dropped": str(drop_id)}


# --- Contacts ---


@router.get("/contacts", response_model=list[ContactOut])
def list_contacts(db: Session = Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    del user
    return db.execute(select(Contact).order_by(Contact.full_name)).scalars().all()


@router.post("/contacts", response_model=ContactOut)
def create_contact(
    body: ContactIn,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(_manage),
):
    del user
    data = body.model_dump()
    data["email_addresses"] = [
        e.strip().lower() for e in (data.get("email_addresses") or []) if e and str(e).strip()
    ]
    c = Contact(**data)
    db.add(c)
    db.commit()
    db.refresh(c)
    return c


@router.patch("/contacts/{contact_id}", response_model=ContactOut)
def update_contact(
    contact_id: UUID,
    body: ContactIn,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(_manage),
):
    del user
    c = db.get(Contact, contact_id)
    if not c:
        raise HTTPException(404, "Not found")
    data = body.model_dump()
    c.full_name = data["full_name"]
    c.organization_id = data.get("organization_id")
    c.email_addresses = [
        e.strip().lower() for e in (data.get("email_addresses") or []) if e and str(e).strip()
    ]
    c.phone_numbers = [p for p in (data.get("phone_numbers") or []) if p]
    c.role = data.get("role")
    db.commit()
    db.refresh(c)
    return c


@router.delete("/contacts/{contact_id}")
def delete_contact(
    contact_id: UUID,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(_manage),
):
    del user
    c = db.get(Contact, contact_id)
    if not c:
        raise HTTPException(404, "Not found")
    db.delete(c)
    db.commit()
    return {"ok": True, "id": str(contact_id)}


# --- Users ---


def _user_out(u: AppUser) -> AppUserOut:
    return AppUserOut(
        id=u.id,
        email=u.email,
        full_name=u.full_name,
        role=u.role.value if hasattr(u.role, "value") else str(u.role),
        is_active=u.is_active,
        has_password=bool(u.password_hash),
    )


def _apply_password(row: AppUser, password: str | None) -> None:
    if password is None:
        return
    raw = password.strip()
    if not raw:
        # Empty string clears local password (Google-only again).
        row.password_hash = None
        return
    from app.services.passwords import hash_password

    try:
        row.password_hash = hash_password(raw)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get("/users", response_model=list[AppUserOut])
def list_users(db: Session = Depends(get_db), user: CurrentUser = Depends(_manage)):
    del user
    rows = db.execute(select(AppUser).order_by(AppUser.full_name)).scalars().all()
    return [_user_out(u) for u in rows]


@router.post("/users", response_model=AppUserOut)
def create_user(
    body: AppUserIn,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(_manage),
):
    del user
    email = body.email.strip().lower()
    if "@" not in email:
        raise HTTPException(400, "email must be a full address")
    existing = db.execute(
        select(AppUser).where(func.lower(AppUser.email) == email)
    ).scalar_one_or_none()
    if existing:
        raise HTTPException(409, "User with this email already exists")
    row = AppUser(
        email=email,
        full_name=body.full_name.strip(),
        role=_user_role(body.role),
        is_active=body.is_active,
    )
    _apply_password(row, body.password)
    db.add(row)
    db.commit()
    db.refresh(row)
    return _user_out(row)


@router.patch("/users/{user_id}", response_model=AppUserOut)
def update_user(
    user_id: UUID,
    body: AppUserIn,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(_manage),
):
    del user
    row = db.get(AppUser, user_id)
    if not row:
        raise HTTPException(404, "Not found")
    email = body.email.strip().lower()
    if "@" not in email:
        raise HTTPException(400, "email must be a full address")
    clash = db.execute(
        select(AppUser).where(func.lower(AppUser.email) == email, AppUser.id != user_id)
    ).scalar_one_or_none()
    if clash:
        raise HTTPException(409, "Another user already uses this email")
    row.email = email
    row.full_name = body.full_name.strip()
    row.role = _user_role(body.role)
    row.is_active = body.is_active
    if "password" in body.model_fields_set:
        _apply_password(row, body.password)
    db.commit()
    db.refresh(row)
    return _user_out(row)


# --- Assignees ---


def _login_for_email(db: Session, email: str) -> AppUser | None:
    return db.execute(
        select(AppUser).where(func.lower(AppUser.email) == email.strip().lower())
    ).scalar_one_or_none()


def _assignee_out(a: Assignee, login: AppUser | None = None) -> AssigneeOut:
    role = None
    uid = None
    if login is not None:
        role = login.role.value if hasattr(login.role, "value") else str(login.role)
        uid = login.id
    return AssigneeOut(
        id=a.id,
        name=a.name,
        email=a.email,
        source=a.source,
        is_active=a.is_active,
        show_in_picker=bool(getattr(a, "show_in_picker", True)),
        label=a.label,
        local_part=a.local_part,
        login_user_id=uid,
        login_role=role,
        has_login=login is not None,
    )


@router.get("/assignees", response_model=list[AssigneeOut])
def list_assignees(
    include_inactive: bool = False,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    """Assignable owners: scraped mailbox local-parts + Admin-managed people."""
    del user
    if include_inactive:
        sync_mailbox_assignees(db)
        db.commit()
        rows = db.execute(
            select(Assignee).order_by(Assignee.source.asc(), Assignee.name.asc())
        ).scalars().all()
    else:
        rows = list_active_assignees(db, sync=True)
    return [_assignee_out(a, _login_for_email(db, a.email)) for a in rows]


@router.post("/assignees", response_model=AssigneeOut)
def create_assignee(
    body: AssigneeIn,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(_manage),
):
    """Create or update an assignable owner (idempotent with GMAIL_MAILBOXES)."""
    del user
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
        existing.show_in_picker = body.show_in_picker
        if existing.source == "mailbox":
            existing.source = "manual"
        db.commit()
        db.refresh(existing)
        return _assignee_out(existing, _login_for_email(db, existing.email))
    a = Assignee(
        name=body.name.strip() or local_part(email),
        email=email,
        source="manual",
        is_active=body.is_active,
        show_in_picker=body.show_in_picker,
    )
    db.add(a)
    db.commit()
    db.refresh(a)
    return _assignee_out(a, _login_for_email(db, a.email))


@router.patch("/assignees/{assignee_id}", response_model=AssigneeOut)
def update_assignee(
    assignee_id: UUID,
    body: AssigneeIn,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(_manage),
):
    del user
    a = db.get(Assignee, assignee_id)
    if not a:
        raise HTTPException(404, "Not found")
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
    a.show_in_picker = body.show_in_picker
    db.commit()
    db.refresh(a)
    return _assignee_out(a, _login_for_email(db, a.email))


@router.post("/assignees/{assignee_id}/enable-login", response_model=AssigneeOut)
def enable_assignee_login(
    assignee_id: UUID,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(_manage),
):
    """Option C: create app_user (member) for this assignee email if missing."""
    del user
    a = db.get(Assignee, assignee_id)
    if not a:
        raise HTTPException(404, "Not found")
    login = _login_for_email(db, a.email)
    if login is None:
        login = AppUser(
            email=a.email.strip().lower(),
            full_name=a.name or local_part(a.email),
            role=ModelUserRole.member,
            is_active=True,
        )
        db.add(login)
        db.commit()
        db.refresh(login)
    return _assignee_out(a, login)


@router.delete("/assignees/{assignee_id}")
def deactivate_assignee(
    assignee_id: UUID,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(_manage),
):
    del user
    a = db.get(Assignee, assignee_id)
    if not a:
        raise HTTPException(404, "Not found")
    a.is_active = False
    db.commit()
    return {"ok": True, "id": str(assignee_id)}


# --- Operator labels ---


def _label_out(row: OperatorLabel) -> OperatorLabelOut:
    return OperatorLabelOut(
        id=row.id,
        kind=row.kind,
        key=row.key,
        label=row.label,
        is_active=row.is_active,
        sort_order=row.sort_order,
        config=dict(row.config or {}),
    )


@router.get("/labels", response_model=list[OperatorLabelOut])
def list_operator_labels(
    kind: str | None = None,
    include_inactive: bool = False,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    del user
    return [
        _label_out(r)
        for r in label_svc.list_labels(db, kind=kind, include_inactive=include_inactive)
    ]


@router.post("/labels", response_model=OperatorLabelOut)
def create_operator_label(
    body: OperatorLabelIn,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(_manage),
):
    del user
    row = label_svc.create_label(
        db,
        kind=body.kind,
        key=body.key,
        label=body.label,
        config=body.config,
        sort_order=body.sort_order,
        is_active=body.is_active,
    )
    db.commit()
    db.refresh(row)
    return _label_out(row)


@router.patch("/labels/{label_id}", response_model=OperatorLabelOut)
def update_operator_label(
    label_id: UUID,
    body: OperatorLabelPatch,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(_manage),
):
    del user
    row = db.get(OperatorLabel, label_id)
    if not row:
        raise HTTPException(404, "Not found")
    label_svc.update_label(
        db,
        row,
        key=body.key,
        label=body.label,
        is_active=body.is_active,
        sort_order=body.sort_order,
        config=body.config,
    )
    db.commit()
    db.refresh(row)
    return _label_out(row)


@router.delete("/labels/{label_id}")
def deactivate_operator_label(
    label_id: UUID,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(_manage),
):
    del user
    row = db.get(OperatorLabel, label_id)
    if not row:
        raise HTTPException(404, "Not found")
    row.is_active = False
    db.commit()
    return {"ok": True, "id": str(label_id)}


# --- Teams ---


def _team_out(db: Session, team: Team) -> TeamOut:
    member_ids = [
        m.user_id
        for m in db.execute(
            select(TeamMember).where(TeamMember.team_id == team.id)
        ).scalars()
    ]
    return TeamOut(
        id=team.id,
        name=team.name,
        lead_user_id=team.lead_user_id,
        member_ids=member_ids,
    )


@router.get("/teams", response_model=list[TeamOut])
def list_teams(db: Session = Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    del user
    rows = db.execute(select(Team).order_by(Team.name)).scalars().all()
    return [_team_out(db, t) for t in rows]


@router.post("/teams", response_model=TeamOut)
def create_team(
    body: TeamIn,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(_manage),
):
    del user
    name = body.name.strip()
    if not name:
        raise HTTPException(400, "name is required")
    if body.lead_user_id and not db.get(AppUser, body.lead_user_id):
        raise HTTPException(400, "lead_user_id not found")
    team = Team(name=name, lead_user_id=body.lead_user_id)
    db.add(team)
    db.commit()
    db.refresh(team)
    return _team_out(db, team)


@router.patch("/teams/{team_id}", response_model=TeamOut)
def update_team(
    team_id: UUID,
    body: TeamIn,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(_manage),
):
    del user
    team = db.get(Team, team_id)
    if not team:
        raise HTTPException(404, "Not found")
    name = body.name.strip()
    if not name:
        raise HTTPException(400, "name is required")
    if body.lead_user_id and not db.get(AppUser, body.lead_user_id):
        raise HTTPException(400, "lead_user_id not found")
    team.name = name
    team.lead_user_id = body.lead_user_id
    db.commit()
    db.refresh(team)
    return _team_out(db, team)


@router.put("/teams/{team_id}/members", response_model=TeamOut)
def set_team_members(
    team_id: UUID,
    body: TeamMembersIn,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(_manage),
):
    del user
    team = db.get(Team, team_id)
    if not team:
        raise HTTPException(404, "Not found")
    wanted = list(dict.fromkeys(body.user_ids))
    for uid in wanted:
        if not db.get(AppUser, uid):
            raise HTTPException(400, f"Unknown user_id: {uid}")
    existing = (
        db.execute(select(TeamMember).where(TeamMember.team_id == team_id)).scalars().all()
    )
    existing_ids = {m.user_id for m in existing}
    for m in existing:
        if m.user_id not in wanted:
            db.delete(m)
    for uid in wanted:
        if uid not in existing_ids:
            db.add(TeamMember(team_id=team_id, user_id=uid))
    db.commit()
    db.refresh(team)
    return _team_out(db, team)


# --- Routing rules ---


def _rule_out(db: Session, rule: RoutingRule) -> RoutingRuleOut:
    owner_label = None
    if rule.set_owner_id:
        owner = db.get(Assignee, rule.set_owner_id)
        if owner:
            owner_label = owner.label
    return RoutingRuleOut(
        id=rule.id,
        name=rule.name,
        match_type=rule.match_type.value if rule.match_type else None,
        match_keywords=list(rule.match_keywords or []),
        match_domain=rule.match_domain,
        set_owner_id=rule.set_owner_id,
        set_owner_label=owner_label,
        set_team_id=rule.set_team_id,
        set_priority=rule.set_priority.value if rule.set_priority else None,
        is_active=rule.is_active,
    )


def _parse_object_type(value: str | None) -> ObjectType | None:
    if value is None or value == "":
        return None
    try:
        return ObjectType(value)
    except ValueError as exc:
        raise HTTPException(400, f"Invalid match_type: {value}") from exc


def _object_type_label(value: str) -> str:
    return value.replace("_", " ").strip().title()


@router.get("/object-types", response_model=ObjectTypesOut)
def list_object_types(user: CurrentUser = Depends(get_current_user)):
    """Engine object types from ObjectType enum — single source for Admin selects."""
    del user
    return ObjectTypesOut(
        items=[
            ObjectTypeOptionOut(value=t.value, label=_object_type_label(t.value))
            for t in ObjectType
        ]
    )


def _parse_priority(value: str | None) -> Priority | None:
    if value is None or value == "":
        return None
    try:
        return Priority(value)
    except ValueError as exc:
        raise HTTPException(400, f"Invalid set_priority: {value}") from exc


@router.get("/routing-rules", response_model=list[RoutingRuleOut])
def list_rules(db: Session = Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    del user
    rows = (
        db.execute(select(RoutingRule).order_by(RoutingRule.created_at.asc())).scalars().all()
    )
    return [_rule_out(db, r) for r in rows]


@router.post("/routing-rules", response_model=RoutingRuleOut)
def create_rule(
    body: RoutingRuleIn,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(_manage),
):
    del user
    if body.set_owner_id and not db.get(Assignee, body.set_owner_id):
        raise HTTPException(400, "set_owner_id not found")
    if body.set_team_id and not db.get(Team, body.set_team_id):
        raise HTTPException(400, "set_team_id not found")
    rule = RoutingRule(
        name=body.name.strip(),
        match_type=_parse_object_type(body.match_type),
        match_keywords=[str(k).strip() for k in (body.match_keywords or []) if str(k).strip()],
        match_domain=(body.match_domain or "").strip().lower() or None,
        set_owner_id=body.set_owner_id,
        set_team_id=body.set_team_id,
        set_priority=_parse_priority(body.set_priority),
        is_active=body.is_active,
    )
    db.add(rule)
    db.commit()
    db.refresh(rule)
    return _rule_out(db, rule)


@router.patch("/routing-rules/{rule_id}", response_model=RoutingRuleOut)
def update_rule(
    rule_id: UUID,
    body: RoutingRulePatch,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(_manage),
):
    del user
    rule = db.get(RoutingRule, rule_id)
    if not rule:
        raise HTTPException(404, "Not found")
    data = body.model_dump(exclude_unset=True)
    if "name" in data and data["name"] is not None:
        rule.name = str(data["name"]).strip()
    if "match_type" in data:
        rule.match_type = _parse_object_type(data["match_type"])
    if "match_keywords" in data and data["match_keywords"] is not None:
        rule.match_keywords = [
            str(k).strip() for k in data["match_keywords"] if str(k).strip()
        ]
    if "match_domain" in data:
        md = data["match_domain"]
        rule.match_domain = (str(md).strip().lower() if md else None) or None
    if "set_owner_id" in data:
        oid = data["set_owner_id"]
        if oid and not db.get(Assignee, oid):
            raise HTTPException(400, "set_owner_id not found")
        rule.set_owner_id = oid
    if "set_team_id" in data:
        tid = data["set_team_id"]
        if tid and not db.get(Team, tid):
            raise HTTPException(400, "set_team_id not found")
        rule.set_team_id = tid
    if "set_priority" in data:
        rule.set_priority = _parse_priority(data["set_priority"])
    if "is_active" in data and data["is_active"] is not None:
        rule.is_active = bool(data["is_active"])
    db.commit()
    db.refresh(rule)
    return _rule_out(db, rule)


@router.delete("/routing-rules/{rule_id}")
def deactivate_rule(
    rule_id: UUID,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(_manage),
):
    del user
    rule = db.get(RoutingRule, rule_id)
    if not rule:
        raise HTTPException(404, "Not found")
    rule.is_active = False
    db.commit()
    return {"ok": True, "id": str(rule_id)}


def _parse_classification_category(value: str | None) -> str:
    cat = (value or "").strip().upper().replace(" ", "_").replace("/", "_")
    if not cat:
        raise HTTPException(400, "match_category is required")
    if cat not in CLASSIFICATION_CATEGORIES:
        raise HTTPException(400, f"Unknown classification category: {value}")
    if cat in {"UNKNOWN", "FOLLOW_UP"}:
        raise HTTPException(400, f"Category not allowed for nudge rules: {cat}")
    return cat


def _classification_rule_out(rule: ClassificationRule) -> ClassificationRuleOut:
    return ClassificationRuleOut(
        id=rule.id,
        name=rule.name,
        match_category=rule.match_category,
        match_mailbox=rule.match_mailbox,
        min_confidence=float(rule.min_confidence),
        promote_to=rule.promote_to,
        is_active=rule.is_active,
    )


@router.get("/classification-rules", response_model=list[ClassificationRuleOut])
def list_classification_rules(
    db: Session = Depends(get_db), user: CurrentUser = Depends(get_current_user)
):
    del user
    rows = (
        db.execute(select(ClassificationRule).order_by(ClassificationRule.created_at.asc()))
        .scalars()
        .all()
    )
    return [_classification_rule_out(r) for r in rows]


@router.post("/classification-rules", response_model=ClassificationRuleOut)
def create_classification_rule(
    body: ClassificationRuleIn,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(_manage),
):
    del user
    promote = (body.promote_to or "pre_confirmed").strip().lower()
    if promote != "pre_confirmed":
        raise HTTPException(400, "promote_to must be pre_confirmed")
    floor = float(body.min_confidence)
    if not 0.0 <= floor <= 1.0:
        raise HTTPException(400, "min_confidence must be between 0 and 1")
    rule = ClassificationRule(
        name=body.name.strip(),
        match_category=_parse_classification_category(body.match_category),
        match_mailbox=(body.match_mailbox or "").strip().lower() or None,
        min_confidence=Decimal(str(round(floor, 3))),
        promote_to=promote,
        is_active=body.is_active,
    )
    db.add(rule)
    db.commit()
    db.refresh(rule)
    return _classification_rule_out(rule)


@router.patch("/classification-rules/{rule_id}", response_model=ClassificationRuleOut)
def update_classification_rule(
    rule_id: UUID,
    body: ClassificationRulePatch,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(_manage),
):
    del user
    rule = db.get(ClassificationRule, rule_id)
    if not rule:
        raise HTTPException(404, "Not found")
    data = body.model_dump(exclude_unset=True)
    if "name" in data and data["name"] is not None:
        rule.name = str(data["name"]).strip()
    if "match_category" in data and data["match_category"] is not None:
        rule.match_category = _parse_classification_category(data["match_category"])
    if "match_mailbox" in data:
        mb = data["match_mailbox"]
        rule.match_mailbox = (str(mb).strip().lower() if mb else None) or None
    if "min_confidence" in data and data["min_confidence"] is not None:
        floor = float(data["min_confidence"])
        if not 0.0 <= floor <= 1.0:
            raise HTTPException(400, "min_confidence must be between 0 and 1")
        rule.min_confidence = Decimal(str(round(floor, 3)))
    if "promote_to" in data and data["promote_to"] is not None:
        promote = str(data["promote_to"]).strip().lower()
        if promote != "pre_confirmed":
            raise HTTPException(400, "promote_to must be pre_confirmed")
        rule.promote_to = promote
    if "is_active" in data and data["is_active"] is not None:
        rule.is_active = bool(data["is_active"])
    db.commit()
    db.refresh(rule)
    return _classification_rule_out(rule)


@router.delete("/classification-rules/{rule_id}")
def deactivate_classification_rule(
    rule_id: UUID,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(_manage),
):
    del user
    rule = db.get(ClassificationRule, rule_id)
    if not rule:
        raise HTTPException(404, "Not found")
    rule.is_active = False
    db.commit()
    return {"ok": True, "id": str(rule_id)}


def _owner_rule_out(
    db: Session,
    rule: OwnerAssignmentRule,
    *,
    assigned_count: int | None = None,
) -> OwnerAssignmentRuleOut:
    label = None
    if rule.set_owner_id:
        owner = db.get(Assignee, rule.set_owner_id)
        if owner is not None:
            label = owner.label
    return OwnerAssignmentRuleOut(
        id=rule.id,
        name=rule.name,
        match_category=rule.match_category,
        set_owner_id=rule.set_owner_id,
        set_owner_label=label,
        is_active=rule.is_active,
        assigned_count=assigned_count,
    )


@router.get("/owner-assignment-rules", response_model=list[OwnerAssignmentRuleOut])
def list_owner_assignment_rules(
    db: Session = Depends(get_db), user: CurrentUser = Depends(get_current_user)
):
    del user
    rows = (
        db.execute(select(OwnerAssignmentRule).order_by(OwnerAssignmentRule.created_at.asc()))
        .scalars()
        .all()
    )
    return [_owner_rule_out(db, row) for row in rows]


@router.post("/owner-assignment-rules", response_model=OwnerAssignmentRuleOut)
def create_owner_assignment_rule(
    body: OwnerAssignmentRuleIn,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(_manage),
):
    assignee = db.get(Assignee, body.set_owner_id)
    if assignee is None or not assignee.is_active:
        raise HTTPException(400, "Owner must be an active assignee")
    rule = OwnerAssignmentRule(
        name=body.name.strip(),
        match_category=_parse_classification_category(body.match_category),
        set_owner_id=assignee.id,
        is_active=body.is_active,
    )
    db.add(rule)
    db.flush()
    from app.services.owner_assignment import assign_unowned_for_rule

    assigned = assign_unowned_for_rule(db, rule, changed_by=user.id)
    db.commit()
    db.refresh(rule)
    return _owner_rule_out(db, rule, assigned_count=assigned)


@router.patch("/owner-assignment-rules/{rule_id}", response_model=OwnerAssignmentRuleOut)
def update_owner_assignment_rule(
    rule_id: UUID,
    body: OwnerAssignmentRulePatch,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(_manage),
):
    rule = db.get(OwnerAssignmentRule, rule_id)
    if not rule:
        raise HTTPException(404, "Not found")
    data = body.model_dump(exclude_unset=True)
    if "name" in data and data["name"] is not None:
        rule.name = str(data["name"]).strip()
    if "match_category" in data and data["match_category"] is not None:
        rule.match_category = _parse_classification_category(data["match_category"])
    if "set_owner_id" in data and data["set_owner_id"] is not None:
        assignee = db.get(Assignee, data["set_owner_id"])
        if assignee is None or not assignee.is_active:
            raise HTTPException(400, "Owner must be an active assignee")
        rule.set_owner_id = assignee.id
    if "is_active" in data and data["is_active"] is not None:
        rule.is_active = bool(data["is_active"])
    from app.services.owner_assignment import assign_unowned_for_rule

    assigned = assign_unowned_for_rule(db, rule, changed_by=user.id)
    db.commit()
    db.refresh(rule)
    return _owner_rule_out(db, rule, assigned_count=assigned)


@router.delete("/owner-assignment-rules/{rule_id}")
def deactivate_owner_assignment_rule(
    rule_id: UUID,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(_manage),
):
    del user
    rule = db.get(OwnerAssignmentRule, rule_id)
    if not rule:
        raise HTTPException(404, "Not found")
    rule.is_active = False
    db.commit()
    return {"ok": True, "id": str(rule_id)}


# --- Ingest config (read-only) ---


@router.get("/ingest-config", response_model=IngestConfigOut)
def ingest_config(
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(_manage),
):
    del db, user
    from app.core.config import get_settings

    s = get_settings()
    return IngestConfigOut(
        mailboxes=s.mailbox_list,
        poll_interval_seconds=s.gmail_poll_interval_seconds,
        bootstrap_query=s.gmail_bootstrap_query,
        credentials_path=s.gmail_credentials_path,
        pre_ai_deny_domains=sorted(s.deny_domains),
        pre_ai_deny_senders=sorted(s.deny_senders),
        pre_ai_deny_labels=sorted(s.deny_labels),
        ai_confidence_auto=s.ai_confidence_auto,
        ai_confidence_suggest=s.ai_confidence_suggest,
        acceptance_window_days=s.acceptance_window_days,
        acceptance_capture_target=s.acceptance_capture_target,
        acceptance_classification_target=s.acceptance_classification_target,
    )


# --- At-risk thresholds (Admin-editable) ---


@router.get("/at-risk-config", response_model=AtRiskConfigOut)
def get_at_risk_config(
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(_manage),
):
    del user
    from app.services.at_risk import load_at_risk_config

    cfg = load_at_risk_config(db)
    return AtRiskConfigOut(
        inactivity_days=cfg.inactivity_days,
        waiting_external_days=cfg.waiting_external_days,
        rfq_missing_info_near_days=cfg.rfq_missing_info_near_days,
        enabled=cfg.enabled,
    )


@router.put("/at-risk-config")
def put_at_risk_config(
    body: AtRiskConfigIn,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(_manage),
):
    from app.services.at_risk import AtRiskConfig, refresh_at_risk_flags, save_at_risk_config

    cfg = save_at_risk_config(
        db,
        AtRiskConfig(
            inactivity_days=body.inactivity_days,
            waiting_external_days=body.waiting_external_days,
            rfq_missing_info_near_days=body.rfq_missing_info_near_days,
            enabled=body.enabled,
        ),
        updated_by=user.id,
    )
    result: dict = {
        "config": AtRiskConfigOut(
            inactivity_days=cfg.inactivity_days,
            waiting_external_days=cfg.waiting_external_days,
            rfq_missing_info_near_days=cfg.rfq_missing_info_near_days,
            enabled=cfg.enabled,
        ).model_dump(),
    }
    if body.refresh_now:
        result["refresh"] = refresh_at_risk_flags(db, config=cfg)
    db.commit()
    return result


@router.post("/at-risk-refresh")
def post_at_risk_refresh(
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(_manage),
):
    del user
    from app.services.at_risk import refresh_at_risk_flags

    summary = refresh_at_risk_flags(db)
    db.commit()
    return summary


# --- Value → priority thresholds (Admin-editable) ---


@router.get("/value-priority-config", response_model=ValuePriorityConfigOut)
def get_value_priority_config(
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(_manage),
):
    del user
    from app.services.value_priority import load_value_priority_config

    cfg = load_value_priority_config(db)
    return ValuePriorityConfigOut(
        high_above_inr=cfg.high_above_inr,
        low_below_inr=cfg.low_below_inr,
        auto_apply_priority=cfg.auto_apply_priority,
        enabled=cfg.enabled,
    )


@router.put("/value-priority-config", response_model=ValuePriorityConfigOut)
def put_value_priority_config(
    body: ValuePriorityConfigIn,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(_manage),
):
    from app.services.value_priority import ValuePriorityConfig, save_value_priority_config

    cfg = save_value_priority_config(
        db,
        ValuePriorityConfig(
            high_above_inr=body.high_above_inr,
            low_below_inr=body.low_below_inr,
            auto_apply_priority=body.auto_apply_priority,
            enabled=body.enabled,
        ),
        updated_by=user.id,
    )
    db.commit()
    return ValuePriorityConfigOut(
        high_above_inr=cfg.high_above_inr,
        low_below_inr=cfg.low_below_inr,
        auto_apply_priority=cfg.auto_apply_priority,
        enabled=cfg.enabled,
    )


# --- Assignee workbook export / import (pre-host bootstrap) ---


@router.get("/assignee-workbooks.zip")
def download_assignee_workbooks_zip(
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(_manage),
):
    """ZIP with one .xlsx per active assignee who owns open work."""
    del user
    from datetime import datetime, timezone

    from app.services.assignee_workbook import build_all_assignee_zip

    payload, meta = build_all_assignee_zip(db)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d")
    headers = {
        "Content-Disposition": f'attachment; filename="WCT_assignee_workbooks_{stamp}.zip"',
        "X-WCT-Workbook-Files": str(meta.get("file_count", 0)),
    }
    return Response(
        content=payload,
        media_type="application/zip",
        headers=headers,
    )


@router.post("/assignee-workbooks/import")
async def import_assignee_workbook_api(
    assignee_id: UUID = Form(...),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(_manage),
):
    """Upload one assignee workbook; apply due / next_action / AI enrichment by code."""
    from app.services.assignee_workbook import import_assignee_workbook

    assignee = db.get(Assignee, assignee_id)
    if not assignee or not assignee.is_active:
        raise HTTPException(400, "Invalid or inactive assignee")
    content = await file.read()
    if not content:
        raise HTTPException(400, "Empty file")
    name = (file.filename or "").lower()
    if name and not (name.endswith(".xlsx") or name.endswith(".xlsm")):
        raise HTTPException(400, "Upload an .xlsx workbook")
    try:
        summary = import_assignee_workbook(
            db,
            assignee=assignee,
            content=content,
            user_id=user.id,
            user_email=user.email,
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    db.commit()
    return summary
