"""Confidence gating for classification (docs/06 §6)."""

from __future__ import annotations

from enum import Enum

from app.core.config import get_settings


class GateOutcome(str, Enum):
    pre_confirmed = "pre_confirmed"  # > auto threshold
    suggested = "suggested"  # suggest..auto inclusive of lower bound
    needs_review = "needs_review"  # below suggest threshold


def gate_confidence(
    confidence: float,
    *,
    auto_threshold: float | None = None,
    suggest_threshold: float | None = None,
) -> GateOutcome:
    """Map classification confidence to triage routing.

    - confidence > auto  → pre_confirmed (auto-create)
    - suggest ≤ confidence ≤ auto → suggested
    - confidence < suggest → needs_review
    """
    settings = get_settings()
    auto = settings.ai_confidence_auto if auto_threshold is None else auto_threshold
    suggest = settings.ai_confidence_suggest if suggest_threshold is None else suggest_threshold

    if confidence > auto:
        return GateOutcome.pre_confirmed
    if confidence >= suggest:
        return GateOutcome.suggested
    return GateOutcome.needs_review
