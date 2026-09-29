from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.sessions import SessionMiddleware

from app.api import (
    ask,
    auth,
    documents,
    emails,
    enrichment,
    health,
    masters,
    notifications,
    objects,
    triage,
    views,
)
from app.core.config import get_settings

settings = get_settings()

app = FastAPI(title="VPS Work Control Tower", version="0.1.0")
app.add_middleware(
    SessionMiddleware,
    secret_key=settings.secret_key,
    same_site="lax",
    https_only=False,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(health.router)
app.include_router(auth.router)
app.include_router(objects.router)
app.include_router(enrichment.router)
app.include_router(documents.router)
app.include_router(emails.router)
app.include_router(triage.router)
app.include_router(views.router)
app.include_router(masters.router)
app.include_router(notifications.router)
app.include_router(ask.router)


@app.get("/")
def root():
    return {"service": "vps-wct", "docs": "/docs"}
