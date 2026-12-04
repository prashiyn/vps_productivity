"""Member RBAC (docs/roles.md)."""

from __future__ import annotations

from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.core.security import CurrentUser, UserRole
from app.services.rbac import (
    assert_member_patch_allowed,
    filter_member_enrichment_fields,
    is_manager,
    validate_member_due_enrichment,
)


def _user(role: UserRole) -> CurrentUser:
    return CurrentUser(id=uuid4(), email="a@vpstechnics.in", full_name="A", role=role)


def test_is_manager():
    assert is_manager(_user(UserRole.admin))
    assert is_manager(_user(UserRole.manager))
    assert not is_manager(_user(UserRole.member))


def test_member_patch_next_action_ok():
    assert_member_patch_allowed(_user(UserRole.member), {"next_action"})


def test_member_patch_estimated_value_ok():
    assert_member_patch_allowed(_user(UserRole.member), {"next_action", "estimated_value"})


def test_member_patch_owner_ok():
    assert_member_patch_allowed(_user(UserRole.member), {"owner_id"})


def test_member_patch_due_forbidden():
    with pytest.raises(HTTPException) as exc:
        assert_member_patch_allowed(_user(UserRole.member), {"due_at"})
    assert exc.value.status_code == 403


def test_member_patch_status_forbidden():
    with pytest.raises(HTTPException) as exc:
        assert_member_patch_allowed(_user(UserRole.member), {"status", "next_action"})
    assert exc.value.status_code == 403


def test_manager_patch_unrestricted():
    assert_member_patch_allowed(_user(UserRole.manager), {"status", "owner_id", "due_at"})


def test_filter_member_enrichment_fields():
    raw = [
        {"field": "next_action", "value": "Call"},
        {"field": "status", "value": "completed"},
        {"field": "due_at", "value": "2026-10-10"},
        {"field": "priority", "value": "high"},
    ]
    out = filter_member_enrichment_fields(raw, role=UserRole.member)
    assert {f["field"] for f in out} == {"next_action", "due_at"}


def test_filter_member_enrichment_allows_follow_up_and_value():
    raw = [
        {"field": "follow_up_at", "value": "2026-11-08"},
        {"field": "follow_up_note", "value": "Chase quote"},
        {"field": "estimated_value", "value": 250000},
        {"field": "status", "value": "completed"},
    ]
    out = filter_member_enrichment_fields(raw, role=UserRole.member)
    assert {f["field"] for f in out} == {
        "follow_up_at",
        "follow_up_note",
        "estimated_value",
    }


def test_due_enrichment_requires_next_action():
    with pytest.raises(HTTPException) as exc:
        validate_member_due_enrichment(
            [{"field": "due_at", "value": "2026-10-10"}],
            current_next_action=None,
            role=UserRole.member,
        )
    assert exc.value.status_code == 400


def test_due_enrichment_with_next_ok():
    validate_member_due_enrichment(
        [
            {"field": "due_at", "value": "2026-10-10"},
            {"field": "next_action", "value": "Send quote"},
        ],
        current_next_action=None,
        role=UserRole.member,
    )
