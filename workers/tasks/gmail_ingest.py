"""Gmail ingest — incremental pull per mailbox, canonicalize, enqueue classify for new only."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from redis import Redis
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.models.activity import MailboxSyncState
from app.services import gmail_fetch_retry as fetch_retry
from app.services.ingest import ingest_message
from integrations.gmail.adapter import GmailAdapter, get_gmail_adapter
from workers.celery_app import celery_app

logger = logging.getLogger(__name__)

_LOCK_KEY = "wct:gmail_ingest:lock"
# Refreshed during long bootstrap runs so beat does not start overlapping ingests.
_LOCK_TTL_SECONDS = 60 * 30


def _touch_ingest_lock(redis: Redis) -> None:
    redis.expire(_LOCK_KEY, _LOCK_TTL_SECONDS)


def _apply_ingest_result(
    db: Session,
    totals: dict[str, int],
    result: dict[str, Any],
) -> str | None:
    """Update totals from an ingest result.

    Returns ``raw_email_id`` that should be classified *after* commit, or None.
    Enqueue must wait until the row is visible to other sessions.
    """
    del db  # totals-only; kept for call-site consistency
    if result.get("skipped"):
        totals["skipped"] += 1
        return None
    if result.get("sighting"):
        totals["sightings"] += 1
        return None
    if result.get("is_new"):
        totals["new"] += 1
        if result.get("ignored"):
            totals["ignored"] += 1
            return None
        if result.get("linked_existing"):
            totals["linked"] = totals.get("linked", 0) + 1
            return None
        return str(result["raw_email_id"])
    return None


def _enqueue_classify(raw_email_id: str | None) -> None:
    if not raw_email_id:
        return
    from workers.tasks.classify_extract import classify_extract

    classify_extract.delay(raw_email_id)


def _ingest_fetched(
    db: Session,
    adapter: GmailAdapter,
    mailbox: str,
    gmail_msg: dict[str, Any],
    totals: dict[str, int],
) -> bool:
    """Persist one fetched Gmail message. Returns True on success, False on hard error."""
    mid = gmail_msg.get("id") or "?"
    try:
        result = ingest_message(db, mailbox, gmail_msg, adapter=adapter)
        to_classify = _apply_ingest_result(db, totals, result)
        db.commit()
        _enqueue_classify(to_classify)
        return True
    except IntegrityError:
        db.rollback()
        try:
            result = ingest_message(db, mailbox, gmail_msg, adapter=adapter)
            to_classify = _apply_ingest_result(db, totals, result)
            db.commit()
            _enqueue_classify(to_classify)
            return True
        except Exception:
            db.rollback()
            totals["errors"] += 1
            logger.exception(
                "gmail_ingest retry failed for mailbox=%s message=%s", mailbox, mid
            )
            return False
    except Exception:
        db.rollback()
        totals["errors"] += 1
        logger.exception(
            "gmail_ingest failed for mailbox=%s message=%s", mailbox, mid
        )
        return False


def _fetch_and_ingest(
    db: Session,
    redis: Redis,
    adapter: GmailAdapter,
    mailbox: str,
    mid: str,
    totals: dict[str, int],
    *,
    from_pending: bool,
    prev_attempts: int = 0,
) -> bool:
    """Fetch one message and ingest. On miss, enqueue/backoff. Returns True if ingest ok."""
    gmail_msg, fetch_err = adapter.get_message(mailbox, mid)
    if gmail_msg:
        ok = _ingest_fetched(db, adapter, mailbox, gmail_msg, totals)
        if ok:
            # Clear any pending entry whether this came from drain or history.
            fetch_retry.mark_success(redis, mailbox, mid)
            if from_pending:
                totals["retry_ok"] += 1
        elif from_pending:
            abandoned = (
                fetch_retry.mark_failure(
                    redis, mailbox, mid, "ingest_error", prev_attempts=prev_attempts
                )
                is None
            )
            if abandoned:
                totals["retry_abandoned"] += 1
        return ok

    err = fetch_err or "empty"
    # Permanent miss: never enqueue / clear any pending entry. Transient only retries.
    if err == "not_found":
        fetch_retry.mark_success(redis, mailbox, mid)  # clear if previously pending
        totals["retry_abandoned"] += 1
        logger.info(
            "gmail_ingest abandoned permanent not_found mailbox=%s message=%s",
            mailbox,
            mid,
        )
        return True

    if from_pending:
        abandoned = (
            fetch_retry.mark_failure(
                redis, mailbox, mid, err, prev_attempts=prev_attempts
            )
            is None
        )
        if abandoned:
            totals["retry_abandoned"] += 1
    else:
        fetch_retry.enqueue(redis, mailbox, mid, err)
        totals["pending_retry"] += 1
    return True  # fetch miss after enqueue is not a history-blocking error


def _drain_pending(
    db: Session,
    redis: Redis,
    adapter: GmailAdapter,
    totals: dict[str, int],
) -> None:
    due = fetch_retry.due_items(redis)
    if not due:
        return
    logger.info("gmail_ingest draining %d pending fetch(es)", len(due))
    for i, item in enumerate(due):
        if i % 10 == 0:
            _touch_ingest_lock(redis)
        totals["retried"] += 1
        _fetch_and_ingest(
            db,
            redis,
            adapter,
            item.mailbox,
            item.gmail_message_id,
            totals,
            from_pending=True,
            prev_attempts=item.attempts,
        )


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
    totals = {
        "new": 0,
        "sightings": 0,
        "skipped": 0,
        "ignored": 0,
        "errors": 0,
        "pending_retry": 0,
        "retried": 0,
        "retry_ok": 0,
        "retry_abandoned": 0,
    }

    db = SessionLocal()
    try:
        _drain_pending(db, redis, adapter, totals)

        for mailbox in mailboxes:
            state = db.get(MailboxSyncState, mailbox)
            history_id = state.history_id if state else None
            message_ids, new_history_id = adapter.list_new_messages(mailbox, history_id)
            mailbox_errors = 0

            for i, mid in enumerate(message_ids):
                if i % 10 == 0:
                    _touch_ingest_lock(redis)
                ok = _fetch_and_ingest(
                    db, redis, adapter, mailbox, mid, totals, from_pending=False
                )
                if not ok:
                    mailbox_errors += 1

            # Only advance the cursor after a clean pass. Fetch misses that were
            # enqueued into the retry queue do not block history (deleted mail
            # must not stall the mailbox). Hard ingest errors still hold the cursor.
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

        # Second drain so items enqueued this run with next_at=now get a same-cycle try
        # (no-op if backoff already moved them). Fresh enqueue uses next_at=now so
        # a same-run second drain would immediately re-hit Gmail — skip that; drain
        # only at start is enough. (Keep start-only drain.)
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
