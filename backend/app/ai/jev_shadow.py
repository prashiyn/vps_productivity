"""Compare Jev vs Qwen on a labelled sample. Does not flip the confidence gate.

The live classify path keeps returning the chat-model result until a sample of
at least MIN_SAMPLE rows shows Jev category accuracy >= MIN_ACCURACY (docs/02 §9
classification bar). This module only reports that recommendation.
"""

from __future__ import annotations

from dataclasses import dataclass

MIN_SAMPLE = 20
MIN_ACCURACY = 0.90


@dataclass(frozen=True)
class ShadowRow:
    gold: str
    qwen: str
    jev: str


@dataclass(frozen=True)
class ShadowReport:
    n: int
    qwen_accuracy: float
    jev_accuracy: float
    agreement: float
    flip_gate: bool
    reason: str


def _norm(value: str) -> str:
    return (value or "").strip().upper().replace(" ", "_")


def evaluate_shadow(rows: list[ShadowRow]) -> ShadowReport:
    n = len(rows)
    if n == 0:
        return ShadowReport(
            n=0,
            qwen_accuracy=0.0,
            jev_accuracy=0.0,
            agreement=0.0,
            flip_gate=False,
            reason="empty sample; confidence gate stays on the chat classifier",
        )
    qwen_hit = sum(1 for r in rows if _norm(r.qwen) == _norm(r.gold))
    jev_hit = sum(1 for r in rows if _norm(r.jev) == _norm(r.gold))
    agree = sum(1 for r in rows if _norm(r.qwen) == _norm(r.jev))
    qwen_acc = qwen_hit / n
    jev_acc = jev_hit / n
    agreement = agree / n
    if n < MIN_SAMPLE:
        return ShadowReport(
            n=n,
            qwen_accuracy=qwen_acc,
            jev_accuracy=jev_acc,
            agreement=agreement,
            flip_gate=False,
            reason=f"need at least {MIN_SAMPLE} labelled rows before switching the gate (have {n})",
        )
    if jev_acc < MIN_ACCURACY:
        return ShadowReport(
            n=n,
            qwen_accuracy=qwen_acc,
            jev_accuracy=jev_acc,
            agreement=agreement,
            flip_gate=False,
            reason=f"Jev accuracy {jev_acc:.0%} is below {MIN_ACCURACY:.0%}; gate stays on the chat classifier",
        )
    return ShadowReport(
        n=n,
        qwen_accuracy=qwen_acc,
        jev_accuracy=jev_acc,
        agreement=agreement,
        flip_gate=True,
        reason=(
            f"Jev accuracy {jev_acc:.0%} on {n} rows meets the bar. "
            "Set tasks.classify.provider to jev to use it for the confidence gate."
        ),
    )
