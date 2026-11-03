"""Slice 11 — acceptance harness + ingestion health APIs."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.security import CurrentUser, UserRole, require_roles
from app.schemas.api import IngestHealthOut
from app.services import acceptance as harness

router = APIRouter(prefix="/api", tags=["acceptance"])
_manage = require_roles(UserRole.admin, UserRole.manager)


@router.get("/ingest/health", response_model=IngestHealthOut)
def ingest_health(
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(_manage),
):
    del user
    report = harness.ingest_health_report(db)
    return IngestHealthOut(
        pulled=report["pulled"],
        pending=report["pending"],
        classified=report["classified"],
        linked=report["linked"],
        auto_created=report["auto_created"],
        review=report["review"],
        error=report["error"],
        ignored=report["ignored"],
        window_days=report["window_days"],
        window=report["window"],
        thresholds=report["thresholds"],
        checked_at=report["checked_at"],
    )


@router.get("/acceptance/invariants")
def acceptance_invariants(
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(_manage),
):
    del user
    return harness.invariants_payload(db)


@router.get("/acceptance/report")
def acceptance_report(
    backfill_next_actions: bool = Query(
        False,
        description="When true, fill missing next_action with type defaults before measuring",
    ),
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(_manage),
):
    del user
    report = harness.run_acceptance_report(
        db, backfill_next_actions=backfill_next_actions
    )
    if backfill_next_actions and report.get("backfilled_next_actions"):
        db.commit()
    return report


@router.get("/acceptance/thresholds")
def acceptance_thresholds(
    user: CurrentUser = Depends(_manage),
):
    del user
    return harness.thresholds_payload()


@router.post("/acceptance/backfill-next-actions")
def backfill_next_actions(
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(_manage),
):
    del user
    updated = harness.backfill_missing_next_actions(db)
    db.commit()
    return {"ok": True, "updated": updated}
