"""Unit tests for Redis Gmail fetch pending-retry queue."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.services import gmail_fetch_retry as fetch_retry


class FakeRedis:
    def __init__(self) -> None:
        self._data: dict[str, dict[str, str]] = {}

    def hget(self, name: str, key: str):
        return self._data.get(name, {}).get(key)

    def hset(self, name: str, key: str | None = None, value=None, mapping=None):
        bucket = self._data.setdefault(name, {})
        if mapping:
            bucket.update({str(k): str(v) for k, v in mapping.items()})
        elif key is not None:
            bucket[str(key)] = str(value)
        return 1

    def hdel(self, name: str, *keys: str):
        bucket = self._data.get(name, {})
        n = 0
        for k in keys:
            if k in bucket:
                del bucket[k]
                n += 1
        return n

    def hgetall(self, name: str):
        return dict(self._data.get(name, {}))

    def expire(self, name: str, seconds: int) -> bool:
        return True


def test_backoff_minutes_caps_at_60():
    assert fetch_retry.backoff_minutes(1) == 2
    assert fetch_retry.backoff_minutes(2) == 4
    assert fetch_retry.backoff_minutes(5) == 32
    assert fetch_retry.backoff_minutes(6) == 60
    assert fetch_retry.backoff_minutes(10) == 60


def test_enqueue_and_due_immediate():
    r = FakeRedis()
    now = datetime(2026, 9, 30, 12, 0, tzinfo=timezone.utc)
    item = fetch_retry.enqueue(r, "a@x.com", "mid1", "not_found", now=now)
    assert item.attempts == 0
    assert item.next_at == now
    due = fetch_retry.due_items(r, now=now)
    assert len(due) == 1
    assert due[0].mailbox == "a@x.com"
    assert due[0].gmail_message_id == "mid1"


def test_due_skips_future_next_at():
    r = FakeRedis()
    now = datetime(2026, 9, 30, 12, 0, tzinfo=timezone.utc)
    fetch_retry.enqueue(r, "a@x.com", "mid1", "transient", now=now)
    fetch_retry.mark_failure(
        r, "a@x.com", "mid1", "transient", prev_attempts=0, now=now
    )
    # After first failure: attempts=1, backoff 2 minutes
    due_now = fetch_retry.due_items(r, now=now)
    assert due_now == []
    due_later = fetch_retry.due_items(r, now=now + timedelta(minutes=2))
    assert len(due_later) == 1
    assert due_later[0].attempts == 1


def test_mark_success_removes():
    r = FakeRedis()
    now = datetime(2026, 9, 30, 12, 0, tzinfo=timezone.utc)
    fetch_retry.enqueue(r, "a@x.com", "mid1", "not_found", now=now)
    fetch_retry.mark_success(r, "a@x.com", "mid1")
    assert fetch_retry.due_items(r, now=now) == []


def test_abandon_after_max_attempts():
    r = FakeRedis()
    now = datetime(2026, 9, 30, 12, 0, tzinfo=timezone.utc)
    fetch_retry.enqueue(r, "a@x.com", "mid1", "not_found", now=now)
    result = None
    for i in range(fetch_retry.MAX_ATTEMPTS):
        result = fetch_retry.mark_failure(
            r,
            "a@x.com",
            "mid1",
            "not_found",
            prev_attempts=i,
            now=now + timedelta(hours=i),
        )
    assert result is None
    assert r.hgetall(fetch_retry.PENDING_KEY) == {}


def test_enqueue_preserves_existing_attempts():
    r = FakeRedis()
    now = datetime(2026, 9, 30, 12, 0, tzinfo=timezone.utc)
    fetch_retry.enqueue(r, "a@x.com", "mid1", "not_found", now=now)
    fetch_retry.mark_failure(
        r, "a@x.com", "mid1", "not_found", prev_attempts=0, now=now
    )
    # Re-enqueue from a fresh history sighting should keep attempts=1
    again = fetch_retry.enqueue(r, "a@x.com", "mid1", "not_found", now=now)
    assert again.attempts == 1
