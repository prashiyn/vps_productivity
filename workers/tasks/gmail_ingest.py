"""Gmail ingest — incremental pull per mailbox, canonicalize, enqueue classify for new only."""

from __future__ import annotations

import logging
from datetime import datetime, timezone

from redis import Redis
from sqlalchemy.exc import IntegrityError

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.models.activity import MailboxSyncState
from app.services.ingest import ingest_message
from integrations.gmail.adapter import get_gmail_adapter
from workers.celery_app import celery_app

logger = logging.getLogger(__name__)

_LOCK_KEY = "wct:gmail_ingest:lock"
# Hold longer than a typical bootstrap pass; released in finally.
_LOCK_TTL_SECONDS = 60 * 30


@celery_app.task(name="workers.tasks.gmail_ingest.gmail_ingest")
def gmail_ingest() -> dict:
    settings = get_settings()
    mailboxes = settings.mailbox_list
    if not mailboxes:
        logger.info("gmail_ingest: no mailboxes configured")
        return {"status": "ok", "mailboxes": 0, "new": 0, "sightings": 0, "skipped": 0}

    # Prevent overlapping beat/manual runs from racing the same Message-IDs.
    redis = Redis.from_url(settings.redis_url)
    got_lock = bool(redis.set(_LOCK_KEY, "1", nx=True, ex=_LOCK_TTL_SECONDS))
    if not got_lock:
        logger.info("gmail_ingest: skipped (another run holds the lock)")
        return {"status": "skipped", "reason": "locked"}

    adapter = get_gmail_adapter()
    totals = {"new": 0, "sightings": 0, "skipped": 0, "ignored": 0, "errors": 0}

    db = SessionLocal()
    try:
        for mailbox in mailboxes:
            state = db.get(MailboxSyncState, mailbox)
            history_id = state.history_id if state else None
            message_ids, new_history_id = adapter.list_new_messages(mailbox, history_id)
            mailbox_errors = 0

            for mid in message_ids:
                try:
                    gmail_msg = adapter.get_message(mailbox, mid)
                    if not gmail_msg:
                        totals["skipped"] += 1
                        continue
                    result = ingest_message(db, mailbox, gmail_msg, adapter=adapter)
                    if result.get("skipped"):
                        totals["skipped"] += 1
                    elif result.get("sighting"):
                        totals["sightings"] += 1
                    elif result.get("is_new"):
                        totals["new"] += 1
                        if result.get("ignored"):
                            totals["ignored"] += 1
                        else:
                            # Lazy import avoids circular imports with classify_extract
                            from workers.tasks.classify_extract import classify_extract

                            classify_extract.delay(result["raw_email_id"])
                    db.commit()
                except IntegrityError:
                    # Last-resort: concurrent insert won; retry as sighting path.
                    db.rollback()
                    try:
                        gmail_msg = adapter.get_message(mailbox, mid)
                        if gmail_msg:
                            result = ingest_message(db, mailbox, gmail_msg, adapter=adapter)
                            db.commit()
                            if result.get("sighting") or result.get("skipped"):
                                totals["sightings"] += 1
                            elif result.get("is_new"):
                                totals["new"] += 1
                                if not result.get("ignored"):
                                    from workers.tasks.classify_extract import classify_extract

                                    classify_extract.delay(result["raw_email_id"])
                            else:
                                totals["skipped"] += 1
                        else:
                            totals["skipped"] += 1
                    except Exception:
                        db.rollback()
                        mailbox_errors += 1
                        totals["errors"] += 1
                        logger.exception(
                            "gmail_ingest retry failed for mailbox=%s message=%s",
                            mailbox,
                            mid,
                        )
                except Exception:
                    db.rollback()
                    mailbox_errors += 1
                    totals["errors"] += 1
                    logger.exception(
                        "gmail_ingest failed for mailbox=%s message=%s", mailbox, mid
                    )

            # Only advance the cursor after a clean pass. Otherwise a failed
            # message is permanently skipped by incremental history sync.
            if new_history_id is not None and mailbox_errors == 0:
                if state is None:
                    state = MailboxSyncState(mailbox=mailbox, history_id=new_history_id)
                    db.add(state)
                else:
                    state.history_id = new_history_id
                    state.updated_at = datetime.now(timezone.utc)
                db.commit()
            elif mailbox_errors:
                logger.warning(
                    "gmail_ingest mailbox=%s left history unchanged due to %d errors "
                    "(will retry missed messages on next run)",
                    mailbox,
                    mailbox_errors,
                )

            logger.info(
                "gmail_ingest mailbox=%s messages=%d history=%s errors=%d",
                mailbox,
                len(message_ids),
                new_history_id if mailbox_errors == 0 else history_id,
                mailbox_errors,
            )
    finally:
        db.close()
        try:
            redis.delete(_LOCK_KEY)
        except Exception:
            logger.warning("gmail_ingest: failed to release lock", exc_info=True)

    return {
        "status": "ok",
        "mailboxes": len(mailboxes),
        **totals,
    }


@celery_app.task(name="workers.tasks.gmail_ingest.reset_mailbox_sync")
def reset_mailbox_sync(mailbox: str | None = None) -> dict:
    """Clear mailbox_sync_state so the next ingest re-bootstraps (heal missed pulls).

    If mailbox is None, resets every configured GMAIL_MAILBOXES entry.
    """
    settings = get_settings()
    targets = (
        [mailbox.strip()]
        if mailbox and mailbox.strip()
        else list(settings.mailbox_list)
    )
    db = SessionLocal()
    cleared: list[str] = []
    try:
        for m in targets:
            state = db.get(MailboxSyncState, m)
            if state is not None:
                db.delete(state)
                cleared.append(m)
            else:
                # Also try case variants already stored
                from sqlalchemy import select

                row = db.execute(
                    select(MailboxSyncState).where(MailboxSyncState.mailbox == m)
                ).scalar_one_or_none()
                if row:
                    db.delete(row)
                    cleared.append(m)
        db.commit()
    finally:
        db.close()
    logger.info("reset_mailbox_sync cleared=%s", cleared)
    # Kick a fresh ingest (lock will serialize if one is already running)
    gmail_ingest.delay()
    return {"status": "ok", "cleared": cleared, "ingest_queued": True}
