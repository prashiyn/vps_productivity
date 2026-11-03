"""Periodic recompute of business_object.is_at_risk (docs/05 §10)."""

from __future__ import annotations

import logging

from app.core.db import SessionLocal
from app.services.at_risk import refresh_at_risk_flags
from workers.celery_app import celery_app

logger = logging.getLogger(__name__)


@celery_app.task(name="workers.tasks.at_risk_refresh.at_risk_refresh")
def at_risk_refresh() -> dict:
    db = SessionLocal()
    try:
        result = refresh_at_risk_flags(db)
        db.commit()
        logger.info("at_risk_refresh: %s", result)
        return result
    except Exception as exc:
        db.rollback()
        logger.exception("at_risk_refresh failed")
        return {"status": "error", "error": str(exc)}
    finally:
        db.close()
