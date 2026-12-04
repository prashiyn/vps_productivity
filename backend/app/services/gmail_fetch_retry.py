"""Redis-backed pending queue for Gmail message fetches that missed on first try."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Protocol

logger = logging.getLogger(__name__)

PENDING_KEY = "wct:gmail_fetch_pending"
MAX_ATTEMPTS = 8
# Backoff minutes: min(2^attempt, 60) after each failed try (attempt is 1-based after fail).
_FIELD_SEP = "\t"


class RedisHash(Protocol):
    def hget(self, name: str, key: str) -> bytes | str | None: ...
    def hset(self, name: str, key: str | None = None, value: Any = None, mapping: dict | None = None) -> Any: ...
    def hdel(self, name: str, *keys: str) -> Any: ...
    def hgetall(self, name: str) -> dict: ...


@dataclass(frozen=True)
class PendingFetch:
    mailbox: str
    gmail_message_id: str
    attempts: int
    next_at: datetime
    last_error: str | None = None


def _field(mailbox: str, message_id: str) -> str:
    return f"{mailbox}{_FIELD_SEP}{message_id}"


def _parse_field(field: str) -> tuple[str, str] | None:
    if _FIELD_SEP not in field:
        return None
    mailbox, mid = field.split(_FIELD_SEP, 1)
    if not mailbox or not mid:
        return None
    return mailbox, mid


def _decode(raw: bytes | str | None) -> str | None:
    if raw is None:
        return None
    if isinstance(raw, bytes):
        return raw.decode("utf-8")
    return str(raw)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def backoff_minutes(attempts_after_fail: int) -> int:
    """attempts_after_fail is the attempt count after recording this failure (1..MAX)."""
    return min(2 ** max(attempts_after_fail, 1), 60)


def enqueue(
    redis: RedisHash,
    mailbox: str,
    message_id: str,
    error: str,
    *,
    now: datetime | None = None,
) -> PendingFetch:
    """Add or refresh a pending fetch. Does not bump attempts on first create;
    immediate retry eligibility (next_at=now) so the next drain can pick it up.
    """
    now = now or _now()
    field = _field(mailbox, message_id)
    existing_raw = _decode(redis.hget(PENDING_KEY, field))
    attempts = 0
    if existing_raw:
        try:
            prev = json.loads(existing_raw)
            attempts = int(prev.get("attempts") or 0)
        except (json.JSONDecodeError, TypeError, ValueError):
            attempts = 0
    item = PendingFetch(
        mailbox=mailbox,
        gmail_message_id=message_id,
        attempts=attempts,
        next_at=now,
        last_error=error,
    )
    _save(redis, item)
    return item


def due_items(redis: RedisHash, *, now: datetime | None = None) -> list[PendingFetch]:
    now = now or _now()
    out: list[PendingFetch] = []
    raw_map = redis.hgetall(PENDING_KEY) or {}
    for field_b, value_b in raw_map.items():
        field = _decode(field_b)
        value = _decode(value_b)
        if not field or not value:
            continue
        parsed = _parse_field(field)
        if not parsed:
            continue
        mailbox, mid = parsed
        try:
            data = json.loads(value)
        except (json.JSONDecodeError, TypeError):
            continue
        next_at_s = data.get("next_at")
        try:
            next_at = datetime.fromisoformat(next_at_s) if next_at_s else now
            if next_at.tzinfo is None:
                next_at = next_at.replace(tzinfo=timezone.utc)
        except (TypeError, ValueError):
            next_at = now
        if next_at > now:
            continue
        out.append(
            PendingFetch(
                mailbox=mailbox,
                gmail_message_id=mid,
                attempts=int(data.get("attempts") or 0),
                next_at=next_at,
                last_error=data.get("last_error"),
            )
        )
    out.sort(key=lambda p: (p.next_at, p.mailbox, p.gmail_message_id))
    return out


def mark_success(redis: RedisHash, mailbox: str, message_id: str) -> None:
    redis.hdel(PENDING_KEY, _field(mailbox, message_id))


def mark_failure(
    redis: RedisHash,
    mailbox: str,
    message_id: str,
    error: str,
    *,
    prev_attempts: int,
    now: datetime | None = None,
) -> PendingFetch | None:
    """Record a failed retry. Returns updated pending item, or None if abandoned."""
    now = now or _now()
    attempts = prev_attempts + 1
    if attempts >= MAX_ATTEMPTS:
        redis.hdel(PENDING_KEY, _field(mailbox, message_id))
        logger.warning(
            "gmail_fetch_pending abandoned mailbox=%s message=%s attempts=%d last_error=%s",
            mailbox,
            message_id,
            attempts,
            error,
        )
        return None
    delay = backoff_minutes(attempts)
    item = PendingFetch(
        mailbox=mailbox,
        gmail_message_id=message_id,
        attempts=attempts,
        next_at=now + timedelta(minutes=delay),
        last_error=error,
    )
    _save(redis, item)
    return item


def _save(redis: RedisHash, item: PendingFetch) -> None:
    payload = {
        "attempts": item.attempts,
        "next_at": item.next_at.astimezone(timezone.utc).isoformat(),
        "last_error": item.last_error,
    }
    redis.hset(PENDING_KEY, _field(item.mailbox, item.gmail_message_id), json.dumps(payload))
