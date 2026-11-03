"""Jev (TypeSafe) decision client for classification only.

POST /v1/decide — choice / noul questions. Not a chat completion.
Does not call Groq and must not pass through the Groq rate limiter.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import httpx
import yaml

from app.schemas.ai_contracts import (
    AI_CLASSIFICATION_CATEGORIES,
    BUSINESS_INTENTS,
    CLASSIFIER_VERSION,
    ClassificationResult,
    EmailContext,
)

logger = logging.getLogger(__name__)

PROMPTS_DIR = Path(__file__).resolve().parent / "prompts"
CRITERIA_PATH = PROMPTS_DIR / "jev_classify.yml"

DEFAULT_ENDPOINT = "https://jevtypesafeai.com/api/v1/decide"
DEFAULT_MODEL = "jev-1.13.0"
DEFAULT_NOUL_THRESHOLD = 0.7
DEFAULT_MAX_BODY_CHARS = 4000

_URGENCY = ("CRITICAL", "HIGH", "MEDIUM", "LOW", "NONE", "UNKNOWN")
_PARTY = ("customer", "supplier", "internal", "other_external", "unknown")


class JevError(Exception):
    """Non-retryable Jev failure (bad request, missing key, invalid answer)."""


def load_criteria(path: Path | None = None) -> dict[str, Any]:
    src = path or CRITERIA_PATH
    with src.open(encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    return data


def build_questions(criteria: dict[str, Any] | None = None) -> dict[str, Any]:
    """Typed questions covering every categorical ClassificationResult field."""
    spec = criteria if criteria is not None else load_criteria()
    cats = spec.get("categories") or {}
    intents = spec.get("intents") or {}
    urgency = spec.get("urgency") or {}
    party = spec.get("party") or {}

    def _choice(instructions: str, keys: tuple[str, ...], blurbs: dict) -> dict[str, Any]:
        return {
            "type": "choice",
            "instructions": instructions,
            "criteria": {k: str(blurbs.get(k) or k.replace("_", " ")) for k in keys},
        }

    return {
        "primary_category": _choice(
            "What is the single primary business category of this inbound email?",
            AI_CLASSIFICATION_CATEGORIES,
            cats,
        ),
        "business_intent": _choice(
            "What is the primary business intent? Prefer a substantive intent over follow_up.",
            BUSINESS_INTENTS,
            intents,
        ),
        "urgency": _choice(
            "How urgent is this email for VPS?",
            _URGENCY,
            urgency,
        ),
        "customer_or_supplier": _choice(
            "What is the sender's relationship to VPS?",
            _PARTY,
            party,
        ),
        "action_required": {
            "type": "noul",
            "instructions": "Does someone need to take a business action because of this email?",
        },
        "is_follow_up": {
            "type": "noul",
            "instructions": "Is this a follow-up, chase, or reminder on an existing matter?",
        },
        "is_reply_to_existing": {
            "type": "noul",
            "instructions": "Is this a reply in an existing email thread rather than a new matter?",
        },
    }


def build_state(email: EmailContext, *, max_body_chars: int = DEFAULT_MAX_BODY_CHARS) -> str:
    """Trimmed state. Extra paragraphs hurt Jev and are billed per input token."""
    body = (email.body_text or "").strip()
    if len(body) > max_body_chars:
        body = body[:max_body_chars]
    lines = [
        f"From: {email.from_email or ''}",
        f"To: {', '.join(email.to_emails or [])}",
        f"Cc: {', '.join(email.cc_emails or [])}",
        f"Subject: {email.subject or ''}",
        f"Attachments: {', '.join(email.attachment_names or [])}",
        f"Organization hint: {email.organization_hint or ''}",
        "",
        body,
    ]
    return "\n".join(lines).strip()


def _clamp01(value: Any) -> float:
    try:
        n = float(value)
    except (TypeError, ValueError):
        return 0.0
    return max(0.0, min(1.0, n))


def _choice(answers: dict[str, Any], name: str) -> tuple[str, float, dict[str, float]]:
    block = answers.get(name) or {}
    if not isinstance(block, dict):
        raise JevError(f"Jev answer {name} is not an object")
    key = str(block.get("choice") or "").strip()
    if not key:
        raise JevError(f"Jev answer {name} missing choice")
    probs_raw = block.get("probabilities") or {}
    probs = {str(k): _clamp01(v) for k, v in probs_raw.items()} if isinstance(probs_raw, dict) else {}
    confidence = _clamp01(block.get("confidence"))
    if confidence == 0.0 and key in probs:
        confidence = probs[key]
    return key, confidence, probs


def _noul(answers: dict[str, Any], name: str, threshold: float) -> bool:
    block = answers.get(name) or {}
    if not isinstance(block, dict):
        return False
    return _clamp01(block.get("noul")) >= threshold


def map_jev_response(
    payload: dict[str, Any],
    *,
    noul_threshold: float = DEFAULT_NOUL_THRESHOLD,
) -> ClassificationResult:
    """Map a /v1/decide payload onto ClassificationResult.

    Deadline, entity_name, and reasoning_brief stay empty — Jev does not generate them.
    """
    answers = payload.get("answers") or {}
    if not isinstance(answers, dict):
        raise JevError("Jev response missing answers")

    category, confidence, probs = _choice(answers, "primary_category")
    intent_raw, _, _ = _choice(answers, "business_intent")
    urgency_raw, _, _ = _choice(answers, "urgency")
    party_raw, _, _ = _choice(answers, "customer_or_supplier")

    intent = intent_raw.strip().lower().replace(" ", "_").replace("-", "_")
    if intent not in BUSINESS_INTENTS:
        intent = "unknown"
    urgency = urgency_raw.strip().upper()
    if urgency not in _URGENCY:
        urgency = "UNKNOWN"
    party = party_raw.strip().lower().replace(" ", "_")
    if party not in _PARTY:
        party = "unknown"

    model = str(payload.get("model") or DEFAULT_MODEL)
    distribution = [{"category": k, "score": v} for k, v in probs.items()]

    return ClassificationResult(
        primary_category=category,
        confidence=confidence,
        distribution=distribution,
        is_reply_to_existing=_noul(answers, "is_reply_to_existing", noul_threshold),
        is_follow_up=_noul(answers, "is_follow_up", noul_threshold),
        business_intent=intent,
        action_required=_noul(answers, "action_required", noul_threshold),
        urgency=urgency,
        deadline=None,
        customer_or_supplier=party,
        entity_name=None,
        reasoning_brief=None,
        model_ref=model,
        classifier_version=CLASSIFIER_VERSION,
    )


class JevClient:
    def __init__(
        self,
        *,
        api_key: str,
        endpoint: str = DEFAULT_ENDPOINT,
        model: str = DEFAULT_MODEL,
        noul_threshold: float = DEFAULT_NOUL_THRESHOLD,
        max_body_chars: int = DEFAULT_MAX_BODY_CHARS,
        timeout_seconds: float = 60.0,
        criteria: dict[str, Any] | None = None,
    ) -> None:
        self.api_key = (api_key or "").strip()
        self.endpoint = endpoint or DEFAULT_ENDPOINT
        self.model = model or DEFAULT_MODEL
        self.noul_threshold = noul_threshold
        self.max_body_chars = max_body_chars
        self.timeout_seconds = timeout_seconds
        self._questions = build_questions(criteria)

    def classify(self, email: EmailContext) -> ClassificationResult:
        if not self.api_key:
            raise JevError("JEV_API_KEY is not set")
        state = build_state(email, max_body_chars=self.max_body_chars)
        body = {"model": self.model, "state": state, "questions": self._questions}
        try:
            response = httpx.post(
                self.endpoint,
                headers={
                    "Authorization": f"Bearer {self.api_key}",
                    "Content-Type": "application/json",
                },
                json=body,
                timeout=self.timeout_seconds,
            )
        except httpx.TimeoutException as exc:
            raise RuntimeError(f"rate_limit: jev timeout: {exc}") from exc
        except httpx.TransportError as exc:
            raise RuntimeError(f"rate_limit: jev transport: {exc}") from exc

        if response.status_code in {429, 502, 503}:
            raise RuntimeError(
                f"rate_limit: jev http {response.status_code}: {response.text[:180]}"
            )
        if response.status_code >= 400:
            raise JevError(f"Jev HTTP {response.status_code}: {response.text[:300]}")
        try:
            payload = response.json()
        except ValueError as exc:
            raise JevError("Jev response was not JSON") from exc
        result = map_jev_response(payload, noul_threshold=self.noul_threshold)
        result.model_ref = self.model
        return result


def jev_settings_from_config(llm_config: dict[str, Any] | None) -> dict[str, Any]:
    block = (llm_config or {}).get("jev") or {}
    return {
        "endpoint": block.get("endpoint") or DEFAULT_ENDPOINT,
        "model": block.get("model") or DEFAULT_MODEL,
        "noul_threshold": float(block.get("noul_threshold") or DEFAULT_NOUL_THRESHOLD),
        "max_body_chars": int(block.get("max_body_chars") or DEFAULT_MAX_BODY_CHARS),
    }
