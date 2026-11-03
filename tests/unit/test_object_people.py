"""Display-only People panel: email participants, internal domain → VPS side."""

from __future__ import annotations

import uuid

from sqlalchemy.orm import Session

from app.models.activity import RawEmail
from app.models.assignee import Assignee
from app.models.enums import ObjectType
from app.models.identity import Contact, Organization
from app.services.object_engine import create_business_object
from app.services.object_people import people_for_object


def test_people_splits_internal_and_external(db_session: Session):
    org = Organization(legal_name="Acme Test Co", email_domains=["acme-test.example"])
    db_session.add(org)
    db_session.flush()
    contact = Contact(
        full_name="Buyer Bob",
        organization_id=org.id,
        email_addresses=["buyer@acme-test.example"],
    )
    owner = Assignee(
        name="Sales",
        email=f"sales-{uuid.uuid4().hex[:6]}@vpstechnics.in",
        source="manual",
        is_active=True,
    )
    db_session.add_all([contact, owner])
    db_session.flush()

    obj = create_business_object(
        db_session,
        object_type=ObjectType.rfq,
        title="People RFQ",
        next_action="Quote",
        organization_id=org.id,
        owner_id=owner.id,
    )
    obj.primary_contact_id = contact.id
    raw = RawEmail(
        subject="RFQ",
        from_email="buyer@acme-test.example",
        to_emails=["sales@vpstechnics.in", "partner@other.example"],
        cc_emails=["ops@vpstechnics.in"],
        object_id=obj.id,
        processing_state="classified",
    )
    db_session.add(raw)
    db_session.flush()

    people = people_for_object(db_session, obj)
    customer_emails = {p.get("email") for p in people["customer_side"] if p.get("email")}
    vps_emails = {p.get("email") for p in people["vps_side"] if p.get("email")}

    assert "buyer@acme-test.example" in customer_emails
    assert "partner@other.example" in customer_emails
    assert "sales@vpstechnics.in" not in customer_emails
    assert "ops@vpstechnics.in" not in customer_emails
    assert any("@vpstechnics.in" in (e or "") for e in vps_emails)
    assert people["organization"]["legal_name"] == "Acme Test Co"
