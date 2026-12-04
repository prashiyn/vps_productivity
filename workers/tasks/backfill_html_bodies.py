"""Backfill body_text from body_html for HTML-only raw emails, then reclassify."""

from __future__ import annotations

import logging
import re

from sqlalchemy import or_, select

from app.core.db import SessionLocal
from app.models.activity import RawEmail
from app.services.html_text import html_to_text
from workers.celery_app import celery_app

logger = logging.getLogger(__name__)

REPROCESS_STATES = frozenset({"classified", "linked", "pending", "review", "error"})
_HTMLISH_RE = re.compile(r"^\s*<", re.DOTALL)


def _needs_html_extract(raw: RawEmail) -> str | None:
    """Return HTML source to convert, or None if body_text is already usable."""
    text = (raw.body_text or "").strip()
    html = (raw.body_html or "").strip()
    if not text:
        return html or None
    # Plain part is accidentally HTML (rare Gmail payloads)
    if _HTMLISH_RE.match(text) and ("<" in text and ">" in text):
        return html or text
    return None


def backfill_html_bodies(
    *,
    limit: int | None = None,
    reclassify: bool = True,
    stagger_seconds: float = 2.0,
) -> dict:
    db = SessionLocal()
    try:
        q = (
            select(RawEmail)
            .where(
                or_(
                    # Classic HTML-only / whitespace plaintext
                    (
                        RawEmail.body_html.is_not(None)
                        & (RawEmail.body_html != "")
                        & or_(
                            RawEmail.body_text.is_(None),
                            RawEmail.body_text == "",
                            RawEmail.body_text.op("~")(r"^\s*$"),
                        )
                    ),
                    # Plaintext column itself looks like HTML markup
                    RawEmail.body_text.op("~")(r"^\s*<"),
                )
            )
            .order_by(RawEmail.received_at.desc().nullslast())
        )
        if limit:
            q = q.limit(limit)
        rows = list(db.execute(q).scalars().all())
        updated_ids: list[str] = []
        empty_html = 0
        for raw in rows:
            source = _needs_html_extract(raw)
            if not source:
                continue
            text = html_to_text(source)
            if not text:
                empty_html += 1
                if raw.body_text and not str(raw.body_text).strip():
                    raw.body_text = ""
                continue
            if (raw.body_text or "").strip() == text:
                continue
            raw.body_text = text
            updated_ids.append(str(raw.id))
        db.commit()
    finally:
        db.close()

    queued = 0
    if reclassify and updated_ids:
        from workers.tasks.classify_extract import classify_extract

        db = SessionLocal()
        try:
            eligible = (
                db.execute(
                    select(RawEmail.id).where(
                        RawEmail.id.in_(updated_ids),
                        RawEmail.processing_state.in_(sorted(REPROCESS_STATES)),
                    )
                )
                .scalars()
                .all()
            )
        finally:
            db.close()

        for i, rid in enumerate(eligible):
            classify_extract.apply_async(
                args=[str(rid), True],
                countdown=max(0.0, i * float(stagger_seconds)),
            )
            queued += 1

    result = {
        "candidates": len(rows),
        "updated": len(updated_ids),
        "html_with_no_text": empty_html,
        "reclassify_queued": queued,
        "updated_ids_sample": updated_ids[:20],
    }
    logger.info(
        "backfill_html_bodies: %s",
        {k: v for k, v in result.items() if k != "updated_ids_sample"},
    )
    return result


@celery_app.task(name="workers.tasks.backfill_html_bodies.backfill_html_bodies")
def backfill_html_bodies_task(
    limit: int | None = None,
    reclassify: bool = True,
    stagger_seconds: float = 2.0,
) -> dict:
    return backfill_html_bodies(
        limit=limit, reclassify=reclassify, stagger_seconds=stagger_seconds
    )
