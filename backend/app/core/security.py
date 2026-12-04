from dataclasses import dataclass
from enum import StrEnum
from typing import Any
from uuid import UUID

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.core.db import get_db


class UserRole(StrEnum):
    admin = "admin"
    manager = "manager"
    member = "member"


@dataclass
class CurrentUser:
    id: UUID | None
    email: str
    full_name: str
    role: UserRole


def get_current_user(request: Request, db: Session = Depends(get_db)) -> CurrentUser:
    from app.core.config import get_settings

    settings = get_settings()
    session_user = request.session.get("user")

    # Local/dev with OAuth not configured: treat as signed-in as the shared
    # operator so Admin diagnostics (ingest health, invariants) work without
    # Google login. Production/staging still require a real session.
    if not session_user and not (settings.google_client_id or "").strip():
        if settings.app_env in {"local", "dev", "development"}:
            session_user = {
                "email": f"dev@{settings.google_allowed_domain}",
                "name": "Dev User",
            }
            request.session["user"] = session_user

    if not session_user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")

    from app.models.identity import AppUser
    from app.models.enums import UserRole as DbUserRole

    email = session_user["email"]
    user = db.query(AppUser).filter(AppUser.email == email).one_or_none()
    local_no_oauth = (
        settings.app_env in {"local", "dev", "development"}
        and not (settings.google_client_id or "").strip()
    )
    if user is None:
        # Only the shared local no-OAuth operator is auto-manager; real Google
        # logins default to member (Admin can promote via Users).
        default_role = DbUserRole.manager if local_no_oauth else DbUserRole.member
        user = AppUser(
            email=email,
            full_name=session_user.get("name") or email,
            role=default_role,
        )
        db.add(user)
        db.commit()
        db.refresh(user)
    elif local_no_oauth and user.role not in (DbUserRole.admin, DbUserRole.manager):
        # Older local installs may have created this as member before admin
        # diagnostics were gated — promote so ingest health / invariants work.
        user.role = DbUserRole.manager
        db.commit()
        db.refresh(user)
    return CurrentUser(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        role=UserRole(user.role.value if hasattr(user.role, "value") else user.role),
    )


def require_roles(*roles: UserRole):
    def _dep(user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
        if user.role not in roles and user.role != UserRole.admin:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient role")
        return user

    return _dep


def visibility_scope(user: CurrentUser) -> dict[str, Any]:
    """Return filter hints for list queries. Managers/admins see all."""
    if user.role in (UserRole.admin, UserRole.manager):
        return {"scope": "all"}
    return {"scope": "self_and_team", "user_id": user.id, "email": user.email}
