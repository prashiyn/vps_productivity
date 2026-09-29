"""Attachment OCR — stub for MVP async path."""

from workers.celery_app import celery_app


@celery_app.task(name="workers.tasks.attachment_ocr.attachment_ocr")
def attachment_ocr(document_id: str) -> dict:
    return {"status": "noop", "document_id": document_id}
