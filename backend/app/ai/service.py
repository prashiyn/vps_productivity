"""AIService Protocol + LiteLLM / Mock implementations (docs/06 §5, docs/08, docs/09)."""

from __future__ import annotations

import json
import logging
import os
import re
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

from pydantic import ValidationError

from app.ai.summary_families import build_summarizer_user_payload, get_summary_prompt
from app.core.config import Settings, get_settings
from app.schemas.ai_contracts import (
    CLASSIFICATION_CATEGORIES,
    CLASSIFIER_VERSION,
    ClassificationResult,
    Commitment,
    EmailContext,
    EnrichmentResult,
    ExtractionResult,
    ObjectContext,
    ThreadContext,
    ThreadSummaryResult,
)

logger = logging.getLogger(__name__)

PROMPTS_DIR = Path(__file__).resolve().parent / "prompts"

_JSON_FENCE_RE = re.compile(r"```(?:json)?\s*([\s\S]*?)\s*```", re.IGNORECASE)


def load_prompt(name: str) -> str:
    path = PROMPTS_DIR / name
    if not path.is_file():
        raise FileNotFoundError(f"Prompt file not found: {path}")
    return path.read_text(encoding="utf-8").strip()


def parse_json_payload(text: str) -> Any:
    """Extract JSON from model text; raise ValueError if unparseable."""
    raw = (text or "").strip()
    if not raw:
        raise ValueError("Empty model response")
    fence = _JSON_FENCE_RE.search(raw)
    if fence:
        raw = fence.group(1).strip()
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        start, end = raw.find("{"), raw.rfind("}")
        if start >= 0 and end > start:
            return json.loads(raw[start : end + 1])
        raise ValueError(f"Model response is not valid JSON: {raw[:200]}") from None


def _unknown_classification(model: str | None = None, reason: str = "validation_failed") -> ClassificationResult:
    return ClassificationResult(
        primary_category="UNKNOWN",
        confidence=0.0,
        distribution=[{"category": "UNKNOWN", "score": 1.0}],
        business_intent="unknown",
        action_required=False,
        urgency="UNKNOWN",
        deadline=None,
        customer_or_supplier="unknown",
        entity_name=None,
        reasoning_brief=f"Classifier fallback: {reason}",
        model_ref=model,
        classifier_version=CLASSIFIER_VERSION,
    )


@runtime_checkable
class AIService(Protocol):
    def classify(self, email: EmailContext) -> ClassificationResult: ...

    def extract(self, email: EmailContext, category: str) -> ExtractionResult: ...

    def summarize(self, thread: ThreadContext) -> ThreadSummaryResult: ...

    def parse_enrichment(self, obj: ObjectContext, text: str) -> EnrichmentResult: ...

    def extract_commitments(self, thread: ThreadContext) -> list[Commitment]: ...


class MockAIService:
    """Deterministic RFQ classification/extraction for tests and offline runs."""

    model_ref = "mock/deterministic-rfq"

    def classify(self, email: EmailContext) -> ClassificationResult:
        subject = (email.subject or "").lower()
        body = (email.body_text or "").lower()
        blob = f"{subject} {body}"
        if any(w in blob for w in ("personal", "newsletter", "unsubscribe")):
            return ClassificationResult(
                primary_category="IRRELEVANT",
                confidence=0.99,
                distribution=[
                    {"category": "IRRELEVANT", "score": 0.99},
                    {"category": "INFORMATION", "score": 0.01},
                ],
                business_intent="notification",
                action_required=False,
                urgency="NONE",
                customer_or_supplier="other_external",
                reasoning_brief="Looks non-business.",
                model_ref=self.model_ref,
            )
        return ClassificationResult(
            primary_category="RFQ",
            confidence=0.97,
            distribution=[
                {"category": "RFQ", "score": 0.97},
                {"category": "CUSTOMER_COMMUNICATION", "score": 0.02},
                {"category": "INFORMATION", "score": 0.01},
            ],
            is_reply_to_existing=False,
            business_intent="request_quotation",
            action_required=True,
            urgency="HIGH",
            deadline=None,
            customer_or_supplier="customer",
            entity_name=email.organization_hint or _guess_org(email.from_email),
            reasoning_brief="Explicit request to quote / RFQ language.",
            model_ref=self.model_ref,
        )

    def extract(self, email: EmailContext, category: str) -> ExtractionResult:
        org = email.organization_hint or _guess_org(email.from_email)
        contact = email.contact_hint or _guess_contact(email.from_email)
        product = None
        subj = email.subject or ""
        if "cleaning" in subj.lower() or "rfq" in subj.lower():
            product = subj.strip() or "Cleaning system"
        return ExtractionResult(
            organization_name=org,
            contact_name=contact,
            intent="request_for_quotation",
            priority="high",
            deadline={"value": None, "explicit": False},
            product_requested=product or "Automated parts cleaning system",
            requested_actions=["prepare quotation"],
            missing_information=["tank dimensions"],
            attachments_referenced=list(email.attachment_names or []),
            summary_one_liner=subj or "Inbound RFQ",
            field_confidences={
                "organization_name": 0.9 if org else 0.4,
                "contact_name": 0.85 if contact else 0.4,
                "product_requested": 0.95,
                "priority": 0.8,
                "deadline": 0.3,
            },
            model_ref=self.model_ref,
        )

    def summarize(self, thread: ThreadContext) -> ThreadSummaryResult:
        title = thread.title or thread.object_code or "thread"
        deadline = None
        # Prefer deadline from latest message body when present (stale-deadline tests).
        messages = list(thread.messages or [])
        if messages:
            latest = messages[-1]
            body = str(latest.get("body") or "") if isinstance(latest, dict) else str(latest)
            import re

            m = re.search(r"(\d{4}-\d{2}-\d{2})", body)
            if m:
                deadline = m.group(1)
        return ThreadSummaryResult(
            summary=(
                f"{title}: inbound activity recorded. "
                f"Status is {thread.status or 'unknown'}. "
                "Next: confirm triage and complete the next action."
            ),
            current_status=thread.status,
            next_action="Confirm triage and complete the next action",
            important_deadline=deadline,
            model_ref=self.model_ref,
        )

    def parse_enrichment(self, obj: ObjectContext, text: str) -> EnrichmentResult:
        return EnrichmentResult(
            activity_type="verbal_conversation",
            summary=f"Note on {obj.object_code}: {text[:120]}",
            field_updates=[],
            suggested_tasks=[{"title": "Follow up on conversation"}],
            commitments=[],
            model_ref=self.model_ref,
        )

    def extract_commitments(self, thread: ThreadContext) -> list[Commitment]:
        return []


class LiteLLMAIService:
    """Routes tasks through LiteLLM using config/llm_config.yml."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self._llm_config = self.settings.load_llm_config()
        _export_api_keys_to_environ(self.settings)

    def _task_cfg(self, task: str) -> dict[str, Any]:
        tasks = (self._llm_config or {}).get("tasks") or {}
        cfg = tasks.get(task) or {}
        if not cfg.get("model"):
            raise RuntimeError(f"No model configured for task '{task}' in llm_config.yml")
        return cfg

    def _complete(self, task: str, system: str, user: str) -> tuple[str, str]:
        import litellm

        cfg = self._task_cfg(task)
        model = cfg["model"]
        temperature = float(cfg.get("temperature", 0))
        _export_api_keys_to_environ(self.settings)
        response = litellm.completion(
            model=model,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            temperature=temperature,
        )
        content = response.choices[0].message.content or ""
        return content, model

    def classify(self, email: EmailContext) -> ClassificationResult:
        system = load_prompt("classifier.txt")
        user = _email_user_payload(email)
        text, model = self._complete("classify", system, user)
        try:
            data = parse_json_payload(text)
            result = ClassificationResult.model_validate(data)
            result.model_ref = model
            result.classifier_version = CLASSIFIER_VERSION
            return result
        except (ValueError, ValidationError) as first_exc:
            logger.warning("classify validation failed; repair pass: %s", first_exc)
            repair_user = (
                f"{user}\n\n"
                f"Your previous JSON was invalid:\n{first_exc}\n"
                "Return ONLY corrected valid ClassificationResult JSON."
            )
            try:
                text2, model2 = self._complete("classify", system, repair_user)
                data2 = parse_json_payload(text2)
                result = ClassificationResult.model_validate(data2)
                result.model_ref = model2
                result.classifier_version = CLASSIFIER_VERSION
                return result
            except (ValueError, ValidationError) as second_exc:
                logger.error("classify repair failed: %s", second_exc)
                return _unknown_classification(model, reason=str(second_exc)[:200])

    def extract(self, email: EmailContext, category: str) -> ExtractionResult:
        system = load_prompt("extractor.txt").replace("{{category}}", category)
        user = _email_user_payload(email) + f"\ncategory: {category}"
        text, model = self._complete("extract", system, user)
        data = parse_json_payload(text)
        try:
            result = ExtractionResult.model_validate(data)
        except ValidationError as exc:
            raise ValueError(f"ExtractionResult validation failed: {exc}") from exc
        result.model_ref = model
        return result

    def summarize(self, thread: ThreadContext) -> ThreadSummaryResult:
        category = thread.primary_category or thread.object_type
        system, family = get_summary_prompt(category)
        user = build_summarizer_user_payload(thread)
        text, model = self._complete("summarize", system, user)
        try:
            data = parse_json_payload(text)
            result = ThreadSummaryResult.model_validate(data)
            result.model_ref = model
            return result
        except (ValueError, ValidationError) as first_exc:
            logger.warning(
                "summarize validation failed (family=%s); repair pass: %s", family, first_exc
            )
            repair_user = (
                f"{user}\n\n"
                f"Your previous JSON was invalid:\n{first_exc}\n"
                "Return ONLY corrected valid ThreadSummaryResult JSON matching the schema."
            )
            try:
                text2, model2 = self._complete("summarize", system, repair_user)
                data2 = parse_json_payload(text2)
                result = ThreadSummaryResult.model_validate(data2)
                result.model_ref = model2
                return result
            except (ValueError, ValidationError) as second_exc:
                logger.error("summarize repair failed: %s", second_exc)
                raise ValueError(f"ThreadSummaryResult validation failed: {second_exc}") from second_exc

    def parse_enrichment(self, obj: ObjectContext, text: str) -> EnrichmentResult:
        system = load_prompt("enrichment.txt").replace("{{object_code}}", obj.object_code)
        user = json.dumps({"object": obj.model_dump(mode="json"), "text": text})
        content, model = self._complete("parse_enrichment", system, user)
        data = parse_json_payload(content)
        try:
            result = EnrichmentResult.model_validate(data)
        except ValidationError as exc:
            raise ValueError(f"EnrichmentResult validation failed: {exc}") from exc
        result.model_ref = model
        return result

    def extract_commitments(self, thread: ThreadContext) -> list[Commitment]:
        return []


def _email_user_payload(email: EmailContext) -> str:
    return json.dumps(email.model_dump(mode="json"), default=str)


def _guess_org(from_email: str | None) -> str | None:
    if not from_email or "@" not in from_email:
        return None
    domain = from_email.rsplit("@", 1)[-1].lower()
    if domain in {"gmail.com", "yahoo.com", "outlook.com", "hotmail.com"}:
        return None
    base = domain.split(".")[0]
    return base.replace("-", " ").title() if base else None


def _guess_contact(from_email: str | None) -> str | None:
    if not from_email or "@" not in from_email:
        return None
    local = from_email.split("@", 1)[0]
    parts = re.split(r"[._+-]+", local)
    parts = [p for p in parts if p and not p.isdigit()]
    if not parts:
        return None
    return " ".join(p.capitalize() for p in parts[:3])


def _export_api_keys_to_environ(settings: Settings) -> None:
    """LiteLLM reads provider keys from the process environment."""
    mapping = {
        "OPENAI_API_KEY": settings.openai_api_key,
        "ANTHROPIC_API_KEY": settings.anthropic_api_key,
        "GEMINI_API_KEY": settings.gemini_api_key,
        "GOOGLE_API_KEY": settings.gemini_api_key,
        "GROQ_API_KEY": settings.groq_api_key,
    }
    for env_name, value in mapping.items():
        if value and not os.environ.get(env_name):
            os.environ[env_name] = value


def _has_api_keys(settings: Settings) -> bool:
    return bool(
        settings.openai_api_key
        or settings.anthropic_api_key
        or settings.gemini_api_key
        or settings.groq_api_key
        or os.environ.get("OPENAI_API_KEY")
        or os.environ.get("ANTHROPIC_API_KEY")
        or os.environ.get("GEMINI_API_KEY")
        or os.environ.get("GOOGLE_API_KEY")
        or os.environ.get("GROQ_API_KEY")
    )


def get_ai_service(settings: Settings | None = None) -> AIService:
    """Factory: Mock if AI_MOCK=1 or no API keys; else LiteLLM."""
    settings = settings or get_settings()
    if os.environ.get("AI_MOCK", "").strip() == "1" or not _has_api_keys(settings):
        return MockAIService()
    return LiteLLMAIService(settings)


__all__ = [
    "AIService",
    "CLASSIFICATION_CATEGORIES",
    "LiteLLMAIService",
    "MockAIService",
    "get_ai_service",
    "load_prompt",
    "parse_json_payload",
]
