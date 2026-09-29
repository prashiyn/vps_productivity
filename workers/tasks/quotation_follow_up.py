"""Periodic RFQ quotation silence → follow-up tagging."""

from __future__ import annotations

import logging

from app.core.db import SessionLocal
from app.services.quotation_follow_up import evaluate_quotation_silence
from workers.celery_app import celery_app

logger = logging.getLogger(__name__)


@celery_app.task(name="workers.tasks.quotation_follow_up.quotation_follow_up")
def quotation_follow_up() -> dict:
    db = SessionLocal()
    try:
        result = evaluate_quotation_silence(db)
        logger.info("quotation_follow_up: %s", result)
        return result
    finally:
        db.close()
