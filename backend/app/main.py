import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.sessions import SessionMiddleware

from app.api import (
    acceptance,
    ask,
    auth,
    documents,
    emails,
    enrichment,
    health,
    masters,
    notifications,
    objects,
    phase2,
    triage,
    views,
)
from app.core.config import get_settings

settings = get_settings()
logger = logging.getLogger(__name__)


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    # Pre-import LiteLLM so sync thread-pool routes never race first import.
    try:
        from app.ai.service import ensure_litellm

        ensure_litellm()
    except Exception as exc:
        logger.warning("LiteLLM preload skipped: %s", exc)
    yield


app = FastAPI(title="VPS Work Control Tower", version="0.1.0", lifespan=_lifespan)
app.add_middleware(
    SessionMiddleware,
    secret_key=settings.secret_key,
    same_site="lax",
    https_only=False,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    # LAN clients open http://<private-ip>:3010; allow without baking a fixed IP into .env.
    allow_origin_regex=r"https?://(localhost|127\.0\.0\.1|192\.168\.\d{1,3}\.\d{1,3}|10\.\d{1,3}\.\d{1,3}\.\d{1,3}|172\.(1[6-9]|2\d|3[0-1])\.\d{1,3}\.\d{1,3})(:\d+)?$",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(health.router)
app.include_router(auth.router)
app.include_router(objects.router)
app.include_router(phase2.router)
app.include_router(enrichment.router)
app.include_router(documents.router)
app.include_router(emails.router)
app.include_router(triage.router)
app.include_router(views.router)
app.include_router(masters.router)
app.include_router(notifications.router)
app.include_router(acceptance.router)
app.include_router(ask.router)


@app.get("/")
def root():
    return {"service": "vps-wct", "docs": "/docs"}
