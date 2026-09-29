"""Tests for mailbox ↔ Admin assignee sync (idempotent upsert)."""

from __future__ import annotations

import uuid
from unittest.mock import MagicMock, patch

from app.models.assignee import Assignee
from app.services.assignees import sync_mailbox_assignees


class _ScalarResult:
    def __init__(self, value):
        self._value = value

    def scalar_one_or_none(self):
        return self._value

    def scalars(self):
        return self

    def all(self):
        return self._value if isinstance(self._value, list) else []

    def __iter__(self):
        return iter(self.all())


def test_sync_skips_existing_manual_assignee_no_duplicate():
    """Admin-added owner must not error or duplicate when email is in GMAIL_MAILBOXES."""
    existing = Assignee(
        id=uuid.uuid4(),
        name="Aithal",
        email="aithal@vpstechnics.in",
        source="manual",
        is_active=True,
    )
    db = MagicMock()
    # First call: distinct mailboxes from DB → empty; then find existing assignee
    find_calls = {"n": 0}

    def execute(stmt):
        find_calls["n"] += 1
        sql = str(stmt).lower()
        if "raw_email_mailbox" in sql or "mailbox" in sql and "distinct" in sql:
            return _ScalarResult([])
        # select Assignee by email
        return _ScalarResult(existing)

    db.execute.side_effect = execute

    with patch("app.services.assignees.get_settings") as gs:
        gs.return_value.mailbox_list = ["aithal@vpstechnics.in", "other@vpstechnics.in"]
        # other@ not found → insert path; aithal found → skip
        # Simplify: only aithal in list
        gs.return_value.mailbox_list = ["aithal@vpstechnics.in"]
        created = sync_mailbox_assignees(db)

    assert created == 0
    # No insert() executed for aithal — only the select lookups
    assert existing.name == "Aithal"
    assert existing.source == "manual"
    assert existing.is_active is True


def test_sync_reactivates_inactive_manual_assignee():
    existing = Assignee(
        id=uuid.uuid4(),
        name="Aithal",
        email="aithal@vpstechnics.in",
        source="manual",
        is_active=False,
    )
    db = MagicMock()

    def execute(stmt):
        sql = str(stmt).lower()
        if "distinct" in sql:
            return _ScalarResult([])
        return _ScalarResult(existing)

    db.execute.side_effect = execute

    with patch("app.services.assignees.get_settings") as gs:
        gs.return_value.mailbox_list = ["aithal@vpstechnics.in"]
        created = sync_mailbox_assignees(db)

    assert created == 0
    assert existing.is_active is True
