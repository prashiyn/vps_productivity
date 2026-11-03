"""Shared pytest fixtures.

DB tests use an outer transaction + nested savepoint so code that calls
``session.commit()`` (e.g. API handlers) cannot leak rows into the shared
dev/staging database.
"""

from __future__ import annotations

import os

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from app.core.db import Base


def _postgres_url() -> str | None:
    return (
        os.environ.get("TEST_DATABASE_URL")
        or os.environ.get("DATABASE_URL")
        or os.environ.get("DATABASE_URL_SYNC")
    )


@pytest.fixture()
def db_session():
    """Session bound to a connection that always rolls back at teardown."""
    url = _postgres_url()
    if not url:
        pytest.skip("No Postgres DATABASE_URL_SYNC for integration-style unit tests")

    engine = create_engine(url)
    Base.metadata.create_all(engine)
    connection = engine.connect()
    outer = connection.begin()
    SessionLocal = sessionmaker(bind=connection, expire_on_commit=False)
    session = SessionLocal()
    session.begin_nested()

    @event.listens_for(session, "after_transaction_end")
    def _restart_savepoint(sess: Session, transaction) -> None:
        # After a nested commit/rollback, open a new savepoint so further
        # work in the same test still participates in the outer transaction.
        if transaction.nested and not transaction._parent.nested:
            sess.begin_nested()

    try:
        yield session
    finally:
        session.close()
        outer.rollback()
        connection.close()
        engine.dispose()
