"""Classify + extract Celery task — delegates to apply service (Slice 3)."""

from __future__ import annotations

from app.ai.service import get_ai_service
from app.core.db import SessionLocal
from app.services.apply_extraction import TransientLLMError, apply_classification_and_extraction
from workers.celery_app import celery_app


@celery_app.task(
    name="workers.tasks.classify_extract.classify_extract",
    bind=True,
    autoretry_for=(TransientLLMError,),
    retry_backoff=True,
    retry_backoff_max=300,
    retry_jitter=True,
    max_retries=12,
)
def classify_extract(self, raw_email_id: str, force: bool = False) -> dict:
    db = SessionLocal()
    try:
        return apply_classification_and_extraction(
            db, raw_email_id, get_ai_service(), force=force
        )
    finally:
        db.close()
