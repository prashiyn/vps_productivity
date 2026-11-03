from celery import Celery
from celery.schedules import crontab
from celery.signals import worker_process_init

from app.core.config import get_settings

settings = get_settings()


@worker_process_init.connect
def _preload_litellm(**_kwargs) -> None:
    """Warm LiteLLM in each forked worker before tasks race first import."""
    try:
        from app.ai.service import ensure_litellm

        ensure_litellm()
    except Exception:
        pass


celery_app = Celery(
    "wct",
    broker=settings.celery_broker_url,
    backend=settings.celery_result_backend,
    include=[
        "workers.tasks.gmail_ingest",
        "workers.tasks.classify_extract",
        "workers.tasks.attachment_ocr",
        "workers.tasks.summarize",
        "workers.tasks.digest_notify",
        "workers.tasks.reclassify",
        "workers.tasks.quotation_follow_up",
        "workers.tasks.backfill_html_bodies",
        "workers.tasks.at_risk_refresh",
    ],
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    beat_schedule={
        "gmail-ingest": {
            "task": "workers.tasks.gmail_ingest.gmail_ingest",
            "schedule": float(settings.gmail_poll_interval_seconds),
        },
        # Digests + quiet critical backstop once per day (UTC).
        "daily-digest": {
            "task": "workers.tasks.digest_notify.digest_notify",
            "schedule": crontab(
                hour=int(settings.digest_hour_utc),
                minute=int(settings.digest_minute_utc),
            ),
        },
        # Every 6 hours: detect quote-sent backfill + silence follow-up
        "quotation-follow-up": {
            "task": "workers.tasks.quotation_follow_up.quotation_follow_up",
            "schedule": 21600.0,
        },
        # Hourly: recompute is_at_risk from Admin-configurable thresholds
        "at-risk-refresh": {
            "task": "workers.tasks.at_risk_refresh.at_risk_refresh",
            "schedule": 3600.0,
        },
    },
)
