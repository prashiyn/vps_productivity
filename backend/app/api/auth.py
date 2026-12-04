from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse
from authlib.integrations.starlette_client import OAuth
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from starlette.config import Config

from app.core.config import get_settings
from app.core.db import get_db
from app.models.identity import AppUser
from app.schemas.api import PasswordLoginIn
from app.services.passwords import verify_password

router = APIRouter(prefix="/api/auth", tags=["auth"])
settings = get_settings()

_config = Config(
    environ={
        "GOOGLE_CLIENT_ID": settings.google_client_id,
        "GOOGLE_CLIENT_SECRET": settings.google_client_secret,
    }
)
oauth = OAuth(_config)
oauth.register(
    name="google",
    server_metadata_url="https://accounts.google.com/.well-known/openid-configuration",
    client_kwargs={"scope": "openid email profile"},
)


def _start_session(request: Request, *, email: str, name: str, picture: str = "") -> None:
    request.session["user"] = {
        "email": email.lower(),
        "name": name,
        "picture": picture or "",
    }


@router.get("/methods")
def auth_methods():
    """Which sign-in options the UI should show."""
    return {
        "google": bool((settings.google_client_id or "").strip()),
        "password": True,
        "allowed_domain": settings.google_allowed_domain,
    }


@router.get("/login")
async def login(request: Request):
    frontend = settings.frontend_url
    if not settings.google_client_id:
        # Dev fallback when OAuth not configured
        _start_session(
            request,
            email=f"dev@{settings.google_allowed_domain}",
            name="Dev User",
        )
        return RedirectResponse(url=frontend)
    redirect_uri = settings.google_redirect_uri
    return await oauth.google.authorize_redirect(request, redirect_uri)


@router.get("/callback")
async def auth_callback(request: Request):
    token = await oauth.google.authorize_access_token(request)
    info = token.get("userinfo") or {}
    email = (info.get("email") or "").lower()
    domain = email.split("@")[-1] if "@" in email else ""
    if domain != settings.google_allowed_domain.lower():
        return JSONResponse(
            {"detail": f"Email domain must be @{settings.google_allowed_domain}"},
            status_code=403,
        )
    _start_session(
        request,
        email=email,
        name=info.get("name") or email,
        picture=info.get("picture") or "",
    )
    return RedirectResponse(url=settings.frontend_url)


@router.post("/password")
def password_login(
    body: PasswordLoginIn,
    request: Request,
    db: Session = Depends(get_db),
):
    """Email + password sign-in (alongside Google OAuth)."""
    email = (body.email or "").strip().lower()
    password = body.password or ""
    if not email or "@" not in email or not password:
        raise HTTPException(400, "Email and password are required")
    row = db.execute(
        select(AppUser).where(func.lower(AppUser.email) == email)
    ).scalar_one_or_none()
    if (
        row is None
        or not row.is_active
        or not row.password_hash
        or not verify_password(password, row.password_hash)
    ):
        raise HTTPException(401, "Invalid email or password")
    _start_session(request, email=row.email, name=row.full_name or row.email)
    return {
        "ok": True,
        "email": row.email,
        "name": row.full_name,
        "role": row.role.value if hasattr(row.role, "value") else row.role,
    }


@router.get("/me")
async def me(request: Request, db: Session = Depends(get_db)):
    user = request.session.get("user")
    if not user:
        return JSONResponse({"authenticated": False}, status_code=401)

    email = user["email"]
    row = db.query(AppUser).filter(AppUser.email == email).one_or_none()
    if row is None:
        from app.models.enums import UserRole as DbUserRole

        local_no_oauth = (
            settings.app_env in {"local", "dev", "development"}
            and not (settings.google_client_id or "").strip()
        )
        # Shared local bypass → manager; Google sign-in → member until Admin promotes.
        default_role = DbUserRole.manager if local_no_oauth else DbUserRole.member
        row = AppUser(
            email=email,
            full_name=user.get("name") or email,
            role=default_role,
        )
        db.add(row)
        db.commit()
        db.refresh(row)
    return {
        "authenticated": True,
        "id": str(row.id),
        "email": row.email,
        "name": row.full_name,
        "picture": user.get("picture") or None,
        "role": row.role.value if hasattr(row.role, "value") else row.role,
    }


@router.post("/logout")
async def logout(request: Request):
    request.session.clear()
    return {"ok": True}
