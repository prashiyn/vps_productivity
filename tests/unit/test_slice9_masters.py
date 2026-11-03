"""Slice 9 — Masters/Admin: org merge, routing apply, entity write-back, assignees."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.models.activity import RawEmail, RoutingRule
from app.models.assignee import Assignee
from app.models.enums import ObjectType, OrgType, Priority, UniversalStatus
from app.models.identity import AppUser, Contact, Organization
from app.services.apply_extraction import apply_routing_rule
from app.services.assignees import sync_mailbox_assignees
from app.services.entity_resolution import resolve_entities
from app.services.entity_writeback import apply_triage_entity_writeback
from app.services.object_engine import create_business_object

_TEST_DOMAIN = "wct-test.invalid"


def _user(db: Session) -> AppUser:
    u = AppUser(
        email=f"admin-{uuid.uuid4()}@{_TEST_DOMAIN}",
        full_name="Admin Tester",
        role="manager",
    )
    db.add(u)
    db.flush()
    return u


def test_org_merge_unions_domains_and_repoints(db_session: Session):
    keep = Organization(
        legal_name="Acme Keep",
        org_type=OrgType.customer,
        aliases=["Acme"],
        email_domains=["acme.com"],
    )
    drop = Organization(
        legal_name="Acme Drop",
        org_type=OrgType.customer,
        aliases=["ACME Ltd"],
        email_domains=["acme.co.in"],
    )
    db_session.add_all([keep, drop])
    db_session.flush()

    user = _user(db_session)
    obj = create_business_object(
        db_session,
        object_type=ObjectType.rfq,
        title="Quote",
        organization_id=drop.id,
        created_by=user.id,
    )
    contact = Contact(
        full_name="Buyer",
        organization_id=drop.id,
        email_addresses=["buyer@acme.co.in"],
    )
    db_session.add(contact)
    db_session.flush()

    # Inline merge logic (mirrors API)
    keep.aliases = list({*(keep.aliases or []), *(drop.aliases or []), drop.legal_name})
    keep.email_domains = list(
        {*(d.lower() for d in (keep.email_domains or [])), *(d.lower() for d in (drop.email_domains or []))}
    )
    obj.organization_id = keep.id
    contact.organization_id = keep.id
    db_session.delete(drop)
    db_session.flush()

    assert "acme.com" in keep.email_domains
    assert "acme.co.in" in keep.email_domains
    assert "Acme Drop" in keep.aliases
    assert obj.organization_id == keep.id
    assert contact.organization_id == keep.id

    resolved = resolve_entities(db_session, "anyone@acme.co.in")
    assert resolved.organization_id == keep.id
    assert resolved.match_method == "domain"


def test_entity_writeback_trains_domain_matching(db_session: Session):
    org = Organization(
        legal_name="NewCo",
        org_type=OrgType.customer,
        aliases=[],
        email_domains=[],
    )
    db_session.add(org)
    db_session.flush()

    apply_triage_entity_writeback(
        db_session,
        organization_id=org.id,
        from_email="buyer@newco.example",
        entity_name="New Co Industries",
    )
    db_session.flush()
    db_session.refresh(org)

    assert "newco.example" in [d.lower() for d in (org.email_domains or [])]
    assert any(a.lower() == "new co industries" for a in (org.aliases or []))

    hit = resolve_entities(db_session, "other@newco.example")
    assert hit.organization_id == org.id


def test_apply_routing_rule_sets_owner_by_domain_and_keywords(db_session: Session):
    owner = Assignee(
        name="Sales A",
        email=f"sales-a-{uuid.uuid4()}@{_TEST_DOMAIN}",
        source="manual",
        is_active=True,
    )
    other = Assignee(
        name="Other",
        email=f"other-{uuid.uuid4()}@{_TEST_DOMAIN}",
        source="manual",
        is_active=True,
    )
    db_session.add_all([owner, other])
    db_session.flush()

    # Broader rule created first — must not win when later rule matches better... 
    # Spec: first matching by created_at. So create specific first.
    rule_specific = RoutingRule(
        name="Cleaning RFQs from Acme",
        match_type=ObjectType.rfq,
        match_keywords=["cleaning", "ultrasonic"],
        match_domain="acme.com",
        set_owner_id=owner.id,
        set_priority=Priority.high,
        is_active=True,
    )
    rule_catch = RoutingRule(
        name="Any info → Other",
        match_type=ObjectType.information,
        match_keywords=[],
        match_domain=None,
        set_owner_id=other.id,
        is_active=True,
    )
    db_session.add_all([rule_specific, rule_catch])
    db_session.flush()

    user = _user(db_session)
    obj = create_business_object(
        db_session,
        object_type=ObjectType.rfq,
        title="Ultrasonic cleaning system",
        status=UniversalStatus.triage,
        created_by=user.id,
    )
    raw = RawEmail(
        from_email="buyer@acme.com",
        to_emails=["sales@vpstechnics.in"],
        subject="Need ultrasonic cleaning quotation",
        body_text="Please quote for ultrasonic cleaning line.",
        processing_state="pending",
        received_at=datetime.now(timezone.utc),
    )
    db_session.add(raw)
    db_session.flush()

    matched = apply_routing_rule(db_session, obj, raw, ObjectType.rfq)
    assert matched is not None
    assert matched.id == rule_specific.id
    assert obj.owner_id == owner.id
    assert obj.priority == Priority.high


def test_apply_routing_rule_skips_inactive_and_wrong_type(db_session: Session):
    owner = Assignee(
        name="Svc",
        email=f"svc-{uuid.uuid4()}@{_TEST_DOMAIN}",
        source="manual",
        is_active=True,
    )
    db_session.add(owner)
    db_session.flush()
    inactive = RoutingRule(
        name="Inactive RFQ",
        match_type=ObjectType.rfq,
        match_keywords=[],
        set_owner_id=owner.id,
        is_active=False,
    )
    wrong_type = RoutingRule(
        name="Service only",
        match_type=ObjectType.service_request,
        match_keywords=[],
        set_owner_id=owner.id,
        is_active=True,
    )
    db_session.add_all([inactive, wrong_type])
    db_session.flush()

    user = _user(db_session)
    obj = create_business_object(
        db_session,
        object_type=ObjectType.rfq,
        title="RFQ",
        created_by=user.id,
    )
    raw = RawEmail(
        from_email="x@y.com",
        subject="hi",
        body_text="body",
        processing_state="pending",
    )
    db_session.add(raw)
    db_session.flush()

    assert apply_routing_rule(db_session, obj, raw, ObjectType.rfq) is None
    assert obj.owner_id is None


def test_sync_mailbox_assignees_idempotent_with_manual(db_session: Session, monkeypatch):
    from app.core import config as cfg

    email = f"shared-{uuid.uuid4()}@{_TEST_DOMAIN}"
    manual = Assignee(name="Manual Name", email=email, source="manual", is_active=True)
    db_session.add(manual)
    db_session.flush()

    class FakeSettings:
        mailbox_list = [email]

    monkeypatch.setattr(cfg, "get_settings", lambda: FakeSettings())
    # Also patch where assignees imports it
    monkeypatch.setattr(
        "app.services.assignees.get_settings", lambda: FakeSettings()
    )

    created = sync_mailbox_assignees(db_session)
    db_session.flush()

    assert created == 0
    rows = db_session.query(Assignee).filter(Assignee.email == email).all()
    # SQLAlchemy 2 style
    from sqlalchemy import select

    rows = db_session.execute(select(Assignee).where(Assignee.email == email)).scalars().all()
    assert len(rows) == 1
    assert rows[0].name == "Manual Name"
    assert rows[0].source == "manual"
