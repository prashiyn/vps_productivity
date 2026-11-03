"""Ingest path: fetch miss enqueues retry and does not count as hard error."""

from __future__ import annotations

from unittest.mock import MagicMock

from app.services import gmail_fetch_retry as fetch_retry
from tests.unit.test_gmail_fetch_retry import FakeRedis
from workers.tasks import gmail_ingest as gi


class FakeAdapter:
    def __init__(self, results: dict[str, tuple]):
        # mid -> (msg|None, err|None)
        self.results = results

    def get_message(self, mailbox: str, message_id: str):
        return self.results[(mailbox, message_id)]

    def get_attachment(self, mailbox: str, message_id: str, attachment_id: str) -> bytes:
        return b""


def test_fetch_not_found_abandons_without_enqueue():
    redis = FakeRedis()
    adapter = FakeAdapter({("box@x.com", "m1"): (None, "not_found")})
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
    db = MagicMock()
    ok = gi._fetch_and_ingest(
        db, redis, adapter, "box@x.com", "m1", totals, from_pending=False
    )
    assert ok is True
    assert totals["pending_retry"] == 0
    assert totals["retry_abandoned"] == 1
    assert totals["errors"] == 0
    assert fetch_retry.due_items(redis) == []


def test_fetch_transient_enqueues_and_returns_ok_for_history():
    redis = FakeRedis()
    adapter = FakeAdapter({("box@x.com", "m1"): (None, "transient")})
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
    db = MagicMock()
    ok = gi._fetch_and_ingest(
        db, redis, adapter, "box@x.com", "m1", totals, from_pending=False
    )
    assert ok is True
    assert totals["pending_retry"] == 1
    assert totals["errors"] == 0
    due = fetch_retry.due_items(redis)
    assert len(due) == 1
    assert due[0].gmail_message_id == "m1"


def test_pending_drain_success_clears_queue(monkeypatch):
    redis = FakeRedis()
    fetch_retry.enqueue(redis, "box@x.com", "m1", "transient")
    msg = {"id": "m1", "payload": {}}
    adapter = FakeAdapter({("box@x.com", "m1"): (msg, None)})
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

    def fake_ingest(_db, mailbox, gmail_msg, adapter=None):
        return {"skipped": True, "reason": "already_seen"}

    monkeypatch.setattr(gi, "ingest_message", fake_ingest)
    db = MagicMock()
    gi._drain_pending(db, redis, adapter, totals)
    assert totals["retried"] == 1
    assert totals["retry_ok"] == 1
    assert fetch_retry.due_items(redis) == []


def test_pending_not_found_abandons_immediately():
    redis = FakeRedis()
    fetch_retry.enqueue(redis, "box@x.com", "m1", "transient")
    adapter = FakeAdapter({("box@x.com", "m1"): (None, "not_found")})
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
    db = MagicMock()
    gi._drain_pending(db, redis, adapter, totals)
    assert totals["retried"] == 1
    assert totals["retry_abandoned"] == 1
    assert redis.hgetall(fetch_retry.PENDING_KEY) == {}


def test_pending_abandon_after_transient_failures(monkeypatch):
    redis = FakeRedis()
    # Seed as already at MAX_ATTEMPTS - 1 so one more failure abandons
    item = fetch_retry.enqueue(redis, "box@x.com", "m1", "transient")
    # Force attempts high via mark_failure loop
    now = item.next_at
    for i in range(fetch_retry.MAX_ATTEMPTS - 1):
        fetch_retry.mark_failure(
            redis, "box@x.com", "m1", "transient", prev_attempts=i, now=now
        )

    adapter = FakeAdapter({("box@x.com", "m1"): (None, "transient")})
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
    # Make due by clearing next_at via re-enqueue preserving attempts
    pending = fetch_retry.due_items(redis)
    # After mark_failures next_at is in the future; force due by rewriting
    raw = redis.hget(fetch_retry.PENDING_KEY, "box@x.com\tm1")
    import json
    from datetime import timezone

    data = json.loads(raw)
    data["next_at"] = now.replace(tzinfo=timezone.utc).isoformat()
    redis.hset(fetch_retry.PENDING_KEY, "box@x.com\tm1", json.dumps(data))

    db = MagicMock()
    gi._drain_pending(db, redis, adapter, totals)
    assert totals["retried"] == 1
    assert totals["retry_abandoned"] == 1
    assert redis.hgetall(fetch_retry.PENDING_KEY) == {}
