"""Unit tests for classification confidence gate (docs/06 §6)."""

from app.services.confidence_gate import GateOutcome, gate_confidence


def test_gate_pre_confirmed_above_auto():
    assert gate_confidence(0.96, auto_threshold=0.95, suggest_threshold=0.80) == GateOutcome.pre_confirmed
    assert gate_confidence(0.951) == GateOutcome.pre_confirmed
    assert gate_confidence(1.0) == GateOutcome.pre_confirmed


def test_gate_suggested_inclusive_band():
    # Exactly at auto is still suggested (docs: > 0.95 for auto)
    assert gate_confidence(0.95, auto_threshold=0.95, suggest_threshold=0.80) == GateOutcome.suggested
    assert gate_confidence(0.80, auto_threshold=0.95, suggest_threshold=0.80) == GateOutcome.suggested
    assert gate_confidence(0.90) == GateOutcome.suggested


def test_gate_needs_review_below_suggest():
    assert gate_confidence(0.79, auto_threshold=0.95, suggest_threshold=0.80) == GateOutcome.needs_review
    assert gate_confidence(0.0) == GateOutcome.needs_review
    assert gate_confidence(0.799) == GateOutcome.needs_review
