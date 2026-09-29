"""Thread summarize — Slice 3+."""

from workers.celery_app import celery_app


@celery_app.task(name="workers.tasks.summarize.summarize")
def summarize(object_id: str) -> dict:
    return {"status": "noop", "object_id": object_id}
