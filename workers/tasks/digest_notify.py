"""Daily digests + critical alert backstop — Slice 10 (docs/02 §8)."""

from __future__ import annotations

import logging

from app.core.db import SessionLocal
from app.services.notifications import run_digest_notify_job
from workers.celery_app import celery_app

logger = logging.getLogger(__name__)


@celery_app.task(name="workers.tasks.digest_notify.digest_notify")
def digest_notify() -> dict:
    db = SessionLocal()
    try:
        result = run_digest_notify_job(db)
        db.commit()
        logger.info("digest_notify: %s", result)
        return result
    except Exception as exc:
        db.rollback()
        logger.exception("digest_notify failed")
        return {"status": "error", "error": str(exc)}
    finally:
        db.close()
