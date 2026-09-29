from celery import Celery

from app.core.config import get_settings

settings = get_settings()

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
        "daily-digest": {
            "task": "workers.tasks.digest_notify.digest_notify",
            "schedule": 86400.0,
        },
        # Every 6 hours: detect quote-sent backfill + silence follow-up
        "quotation-follow-up": {
            "task": "workers.tasks.quotation_follow_up.quotation_follow_up",
            "schedule": 21600.0,
        },
    },
)
