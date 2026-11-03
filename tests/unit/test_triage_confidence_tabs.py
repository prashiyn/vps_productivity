"""Triage confidence tab routing (docs/02 Screen 1 / docs/06 §6)."""

from __future__ import annotations

import uuid
from types import SimpleNamespace

from app.api.triage import _collapse_by_object, _confidence_bucket


def test_collapse_by_object_keeps_latest_per_object():
    oid = uuid.uuid4()
    a = SimpleNamespace(id=uuid.uuid4(), object_id=oid)
    b = SimpleNamespace(id=uuid.uuid4(), object_id=oid)
    c = SimpleNamespace(id=uuid.uuid4(), object_id=None)
    # selected is newest-first
    reps, counts = _collapse_by_object([a, b, c])
    assert [r.id for r in reps] == [a.id, c.id]
    assert counts[oid] == 2


def test_confidence_bucket_thresholds():
    raw = SimpleNamespace(object_id="x")
    assert (
        _confidence_bucket(raw, "RFQ", 0.97, auto=0.95, suggest=0.80) == "pre_confirmed"
    )
    assert _confidence_bucket(raw, "RFQ", 0.95, auto=0.95, suggest=0.80) == "pre_confirmed"
    assert _confidence_bucket(raw, "RFQ", 0.90, auto=0.95, suggest=0.80) == "suggested"
    assert _confidence_bucket(raw, "RFQ", 0.80, auto=0.95, suggest=0.80) == "suggested"
    assert _confidence_bucket(raw, "RFQ", 0.79, auto=0.95, suggest=0.80) == "needs_review"


def test_manual_classification_leaves_needs_review_only():
    raw = SimpleNamespace(object_id="x")
    # Below the suggest threshold, a human label leaves Needs review.
    assert (
        _confidence_bucket(raw, "RFQ", 0.40, auto=0.95, suggest=0.80, manual=True)
        == "pre_confirmed"
    )
    assert (
        _confidence_bucket(raw, "RFQ", None, auto=0.95, suggest=0.80, manual=True)
        == "pre_confirmed"
    )
    # Suggested and pre-confirmed bands stay on their existing tabs.
    assert (
        _confidence_bucket(raw, "RFQ", 0.90, auto=0.95, suggest=0.80, manual=True)
        == "suggested"
    )
    assert (
        _confidence_bucket(raw, "RFQ", 0.97, auto=0.95, suggest=0.80, manual=True)
        == "pre_confirmed"
    )
    # AI items with no human label still need review.
    assert (
        _confidence_bucket(raw, "RFQ", 0.40, auto=0.95, suggest=0.80, manual=False)
        == "needs_review"
    )


def test_confidence_bucket_unclassified_and_null():
    raw_none = SimpleNamespace(object_id=None)
    raw_obj = SimpleNamespace(object_id="x")
    assert (
        _confidence_bucket(raw_none, None, 0.99, auto=0.95, suggest=0.80) == "needs_review"
    )
    assert (
        _confidence_bucket(raw_obj, "UNKNOWN", 0.99, auto=0.95, suggest=0.80)
        == "needs_review"
    )
    assert (
        _confidence_bucket(raw_obj, "RFQ", None, auto=0.95, suggest=0.80) == "needs_review"
    )
