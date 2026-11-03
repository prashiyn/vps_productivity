from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, RedirectResponse
from authlib.integrations.starlette_client import OAuth
from sqlalchemy.orm import Session
from starlette.config import Config

from app.core.config import get_settings
from app.core.db import get_db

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


@router.get("/login")
async def login(request: Request):
    frontend = settings.cors_origins[0] if settings.cors_origins else "http://localhost:3010"
    if not settings.google_client_id:
        # Dev fallback when OAuth not configured
        request.session["user"] = {
            "email": f"dev@{settings.google_allowed_domain}",
            "name": "Dev User",
            "picture": "",
        }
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
    request.session["user"] = {
        "email": email,
        "name": info.get("name") or email,
        "picture": info.get("picture") or "",
    }
    frontend = settings.cors_origins[0] if settings.cors_origins else "http://localhost:3000"
    return RedirectResponse(url=frontend)


@router.get("/me")
async def me(request: Request, db: Session = Depends(get_db)):
    user = request.session.get("user")
    if not user:
        return JSONResponse({"authenticated": False}, status_code=401)
    from app.models.identity import AppUser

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
