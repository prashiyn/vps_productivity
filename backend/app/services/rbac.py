"""Object visibility / RBAC.

WCT is used by a small set of operators who monitor many mailboxes and assign
work to many people (assignees). Ownership is for accountability — it must not
hide objects from other signed-in operators.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import Select
from sqlalchemy.orm import Session

from app.core.security import CurrentUser, UserRole
from app.models.business_object import BusinessObject


def apply_visibility_filter(stmt: Select, user: CurrentUser) -> Select:
    """List visibility for business_object queries.

    Any authenticated user sees all objects. Unauthenticated (no user id) sees none.
    """
    if user.role in (UserRole.admin, UserRole.manager, UserRole.member):
        return stmt
    if user.id is None and not user.email:
        return stmt.where(False)
    # Signed-in operator (including member): full list.
    return stmt


def visibility_scope(user: CurrentUser) -> dict[str, Any]:
    if user.id is None and not user.email:
        return {"scope": "none"}
    return {"scope": "all"}


def user_can_view_object(db: Session, user: CurrentUser, obj: BusinessObject) -> bool:
    del db, obj  # unused — any authenticated operator may view
    if user.role in (UserRole.admin, UserRole.manager, UserRole.member):
        return True
    return bool(user.id or user.email)
