"""Unit tests for AI contract parse-or-fail (docs/06 §7)."""

from datetime import date

import pytest
from pydantic import ValidationError

from app.ai.service import MockAIService, get_ai_service, parse_json_payload
from app.schemas.ai_contracts import (
    ClassificationResult,
    DeadlineInfo,
    EnrichmentResult,
    ExtractionResult,
)


def test_classification_result_valid():
    result = ClassificationResult.model_validate(
        {
            "primary_category": "RFQ",
            "confidence": 0.96,
            "distribution": [
                {"category": "RFQ", "score": 0.96},
                {"category": "INFORMATION", "score": 0.04},
            ],
            "is_reply_to_existing": False,
            "reasoning_brief": "Quote request",
        }
    )
    assert result.primary_category == "RFQ"
    assert result.confidence == 0.96
    assert result.business_intent == "unknown"
    assert result.action_required is False
    assert result.urgency == "UNKNOWN"
    assert result.customer_or_supplier == "unknown"
    assert result.classifier_version == "v4"


def test_classification_v2_fields_and_enums():
    result = ClassificationResult.model_validate(
        {
            "primary_category": "RFQ",
            "confidence": 0.9,
            "distribution": [],
            "business_intent": "request_quotation",
            "action_required": True,
            "urgency": "high",
            "deadline": "2026-09-25",
            "customer_or_supplier": "Customer",
            "entity_name": "Acme Eng",
        }
    )
    assert result.business_intent == "request_quotation"
    assert result.urgency == "HIGH"
    assert result.customer_or_supplier == "customer"
    assert result.deadline == date(2026, 9, 25)
    assert result.entity_name == "Acme Eng"


def test_classification_rejects_invalid_intent():
    with pytest.raises(ValidationError):
        ClassificationResult.model_validate(
            {
                "primary_category": "RFQ",
                "confidence": 0.9,
                "distribution": [],
                "business_intent": "not_a_real_intent",
            }
        )


def test_follow_up_category_remaps_to_unknown():
    result = ClassificationResult.model_validate(
        {"primary_category": "FOLLOW_UP", "confidence": 0.8, "distribution": []}
    )
    assert result.primary_category == "UNKNOWN"
    assert result.is_follow_up is True


def test_ignore_category_remaps_to_unknown_for_ai():
    """IGNORE / DUBIOUS are manual-only; model output must not keep them."""
    for cat in ("IGNORE", "DUBIOUS"):
        result = ClassificationResult.model_validate(
            {"primary_category": cat, "confidence": 0.9, "distribution": []}
        )
        assert result.primary_category == "UNKNOWN"


def test_classification_normalizes_category_case():
    result = ClassificationResult.model_validate(
        {"primary_category": "service request", "confidence": 0.9, "distribution": []}
    )
    assert result.primary_category == "SERVICE_REQUEST"


def test_classification_rejects_bad_confidence():
    with pytest.raises(ValidationError):
        ClassificationResult.model_validate(
            {"primary_category": "RFQ", "confidence": 1.5, "distribution": []}
        )


def test_extraction_result_with_deadline():
    result = ExtractionResult.model_validate(
        {
            "organization_name": "ABC Engineering",
            "contact_name": "Mr Rao",
            "intent": "request_for_quotation",
            "priority": "high",
            "deadline": {"value": "2026-09-18", "explicit": True},
            "product_requested": "Automated parts cleaning system",
            "requested_actions": ["prepare quotation"],
            "missing_information": ["tank dimensions"],
            "field_confidences": {"organization_name": 0.99, "deadline": 0.91},
        }
    )
    assert isinstance(result.deadline, DeadlineInfo)
    assert result.deadline.explicit is True
    assert result.field_confidences["deadline"] == 0.91


def test_extraction_rejects_invalid_priority():
    with pytest.raises(ValidationError):
        ExtractionResult.model_validate({"priority": "urgent"})


def test_enrichment_result_valid():
    result = EnrichmentResult.model_validate(
        {
            "activity_type": "verbal_conversation",
            "summary": "Call with Mr Rao",
            "field_updates": [
                {
                    "field": "technical_requirements",
                    "value": "16 hrs/day",
                    "confidence": 0.9,
                }
            ],
            "suggested_tasks": [{"title": "Prepare concept"}],
            "commitments": [{"party": "vps", "text": "Send quotation", "due": "2026-09-18"}],
        }
    )
    assert result.summary.startswith("Call")
    assert result.commitments[0].party == "vps"


def test_parse_json_payload_strips_fence():
    data = parse_json_payload('```json\n{"primary_category": "RFQ", "confidence": 0.9}\n```')
    assert data["primary_category"] == "RFQ"


def test_parse_json_payload_fails_on_prose():
    with pytest.raises(ValueError):
        parse_json_payload("This is not JSON at all.")


def test_malformed_classification_raises():
    with pytest.raises(ValidationError):
        ClassificationResult.model_validate({"confidence": 0.9})  # missing primary_category


def test_mock_ai_service_deterministic_rfq():
    ai = MockAIService()
    from app.schemas.ai_contracts import EmailContext, ThreadContext

    clf = ai.classify(EmailContext(subject="RFQ for cleaning system", body_text="Please quote"))
    assert clf.primary_category == "RFQ"
    assert clf.confidence > 0.95
    assert clf.business_intent == "request_quotation"
    assert clf.classifier_version == "v4"
    ext = ai.extract(EmailContext(subject="RFQ for cleaning system"), "RFQ")
    assert ext.product_requested
    assert ext.model_ref == "mock/deterministic-rfq"
    summary = ai.summarize(
        ThreadContext(
            object_code="RFQ-1",
            title="RFQ",
            object_type="rfq",
            primary_category="RFQ",
            email_snippets=["Please quote"],
        )
    )
    assert summary.summary
    assert summary.next_action


def test_get_ai_service_uses_mock_without_keys(monkeypatch):
    monkeypatch.setenv("AI_MOCK", "1")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    from app.core.config import get_settings

    get_settings.cache_clear()
    svc = get_ai_service()
    assert isinstance(svc, MockAIService)
    get_settings.cache_clear()
