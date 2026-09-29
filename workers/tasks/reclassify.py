"""Queue classify/extract for pending (or force in-place reprocess) raw emails."""

from __future__ import annotations

from sqlalchemy import select

from app.core.db import SessionLocal
from app.models.activity import RawEmail
from workers.celery_app import celery_app

# Non-ignored states eligible for in-place force reclassify + summarize.
REPROCESS_STATES = frozenset({"classified", "linked", "pending", "review", "error"})


@celery_app.task(name="workers.tasks.reclassify.queue_pending_classify")
def queue_pending_classify(
    limit: int = 200,
    force_reset_classified: bool = False,
    force_inplace: bool = False,
    stagger_seconds: float = 2.0,
) -> dict:
    """Enqueue classify_extract for pending/review/error rows.

    Prefer force_inplace=True for classification v2 reprocess: keep business objects,
    call classify_extract(..., force=True) so BO fields + summaries update in place.

    force_reset_classified is deprecated (deleted Gmail objects) and is ignored; use
    force_inplace instead.

    stagger_seconds spaces apply_async countdowns to reduce Groq TPM bursts.
    """
    from workers.tasks.classify_extract import classify_extract

    if force_reset_classified and not force_inplace:
        # Safer default: never delete objects. Route to in-place force reprocess.
        force_inplace = True

    db = SessionLocal()
    queued = 0
    try:
        if force_inplace:
            rows = (
                db.execute(
                    select(RawEmail.id)
                    .where(
                        RawEmail.processing_state.in_(sorted(REPROCESS_STATES)),
                    )
                    .order_by(RawEmail.received_at.desc().nullslast())
                    .limit(limit)
                )
                .scalars()
                .all()
            )
            for i, rid in enumerate(rows):
                classify_extract.apply_async(
                    args=[str(rid), True],
                    countdown=max(0.0, i * float(stagger_seconds)),
                )
                queued += 1
            return {
                "status": "ok",
                "queued": queued,
                "mode": "force_inplace",
                "stagger_seconds": stagger_seconds,
                "limit": limit,
            }

        rows = (
            db.execute(
                select(RawEmail.id)
                .where(RawEmail.processing_state.in_(["pending", "review", "error"]))
                .order_by(RawEmail.received_at.desc().nullslast())
                .limit(limit)
            )
            .scalars()
            .all()
        )
        for i, rid in enumerate(rows):
            classify_extract.apply_async(
                args=[str(rid)],
                countdown=max(0.0, i * float(stagger_seconds)),
            )
            queued += 1
        return {
            "status": "ok",
            "queued": queued,
            "mode": "pending_only",
            "stagger_seconds": stagger_seconds,
            "limit": limit,
        }
    finally:
        db.close()
