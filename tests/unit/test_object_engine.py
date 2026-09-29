"""Unit tests for object engine + RBAC (SQLite-friendly where possible; skip if no Postgres)."""

from __future__ import annotations

import os
import uuid

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.db import Base
from app.core.security import CurrentUser, UserRole
from app.models.activity import AuditLog
from app.models.enums import ObjectType, UniversalStatus
from app.models.identity import AppUser
from app.services.object_engine import change_owner, create_business_object
from app.services.rbac import apply_visibility_filter, visibility_scope


def _postgres_url() -> str | None:
    # Prefer in-network URL when running inside docker compose
    return (
        os.environ.get("TEST_DATABASE_URL")
        or os.environ.get("DATABASE_URL")
        or os.environ.get("DATABASE_URL_SYNC")
    )


@pytest.fixture()
def db_session():
    url = _postgres_url()
    if not url:
        pytest.skip("No Postgres DATABASE_URL_SYNC for integration-style unit tests")
    engine = create_engine(url)
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine)
    session = SessionLocal()
    try:
        yield session
        session.rollback()
    finally:
        session.close()
        engine.dispose()


def test_visibility_scope_manager():
    user = CurrentUser(id=uuid.uuid4(), email="m@x.com", full_name="M", role=UserRole.manager)
    assert visibility_scope(user)["scope"] == "all"


def test_visibility_scope_member():
    uid = uuid.uuid4()
    user = CurrentUser(id=uid, email="u@x.com", full_name="U", role=UserRole.member)
    scope = visibility_scope(user)
    # Small-team operators: ownership is accountability, not visibility.
    assert scope["scope"] == "all"


def test_create_rfq_and_owner_change_writes_audit(db_session: Session):
    user = AppUser(email=f"owner-{uuid.uuid4()}@example.com", full_name="Owner", role="member")
    db_session.add(user)
    db_session.flush()

    obj = create_business_object(
        db_session,
        object_type=ObjectType.rfq,
        title="Test RFQ cleaning system",
        next_action="Prepare quotation",
        created_by=user.id,
    )
    db_session.flush()
    assert obj.code.startswith("RFQ-")
    assert obj.status == UniversalStatus.new

    other = AppUser(email=f"other-{uuid.uuid4()}@example.com", full_name="Other", role="member")
    db_session.add(other)
    db_session.flush()

    change_owner(db_session, obj, other.id, changed_by=user.id)
    db_session.flush()

    audits = db_session.execute(
        select(AuditLog).where(AuditLog.entity_id == obj.id, AuditLog.field == "owner_id")
    ).scalars().all()
    assert len(audits) >= 1
    assert audits[-1].new_value["value"] == str(other.id)
