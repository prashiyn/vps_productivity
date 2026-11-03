"""Jev classification mapping, shadow gate, and chat-model tasks left in place."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import httpx
import yaml

from app.ai.jev import CRITERIA_PATH, build_questions, load_criteria, map_jev_response
from app.ai.jev_shadow import MIN_SAMPLE, ShadowRow, evaluate_shadow
from app.ai.service import LiteLLMAIService
from app.schemas.ai_contracts import (
    AI_CLASSIFICATION_CATEGORIES,
    BUSINESS_INTENTS,
    EmailContext,
)


def test_criteria_cover_contracts():
    spec = load_criteria()
    missing_cats = [c for c in AI_CLASSIFICATION_CATEGORIES if c not in spec["categories"]]
    missing_intents = [i for i in BUSINESS_INTENTS if i not in spec["intents"]]
    assert missing_cats == []
    assert missing_intents == []
    questions = build_questions(spec)
    assert set(questions["primary_category"]["criteria"]) == set(AI_CLASSIFICATION_CATEGORIES)
    assert questions["action_required"]["type"] == "noul"
    assert CRITERIA_PATH.is_file()


def test_map_jev_response_to_classification():
    payload = {
        "model": "jev-1.13.0",
        "answers": {
            "primary_category": {
                "type": "choice",
                "choice": "RFQ",
                "confidence": 0.91,
                "probabilities": {"RFQ": 0.91, "INQUIRY": 0.09},
            },
            "business_intent": {"type": "choice", "choice": "request_quotation", "confidence": 0.8},
            "urgency": {"type": "choice", "choice": "HIGH", "confidence": 0.7},
            "customer_or_supplier": {"type": "choice", "choice": "customer", "confidence": 0.95},
            "action_required": {"type": "noul", "noul": 0.88},
            "is_follow_up": {"type": "noul", "noul": 0.2},
            "is_reply_to_existing": {"type": "noul", "noul": 0.71},
        },
    }
    result = map_jev_response(payload, noul_threshold=0.7)
    assert result.primary_category == "RFQ"
    assert result.confidence == 0.91
    assert result.distribution[0].category == "RFQ"
    assert result.business_intent == "request_quotation"
    assert result.urgency == "HIGH"
    assert result.action_required is True
    assert result.is_follow_up is False
    assert result.is_reply_to_existing is True
    assert result.deadline is None
    assert result.entity_name is None
    assert result.reasoning_brief is None
    assert result.model_ref == "jev-1.13.0"


def test_unknown_intent_falls_back():
    payload = {
        "model": "jev-1.13.0",
        "answers": {
            "primary_category": {"choice": "UNKNOWN", "confidence": 0.4, "probabilities": {}},
            "business_intent": {"choice": "not_a_real_intent", "confidence": 0.2},
            "urgency": {"choice": "WHATEVER", "confidence": 0.1},
            "customer_or_supplier": {"choice": "nope", "confidence": 0.1},
            "action_required": {"noul": 0.1},
            "is_follow_up": {"noul": 0.1},
            "is_reply_to_existing": {"noul": 0.1},
        },
    }
    result = map_jev_response(payload)
    assert result.business_intent == "unknown"
    assert result.urgency == "UNKNOWN"
    assert result.customer_or_supplier == "unknown"


def _service(provider: str, shadow: bool = False) -> LiteLLMAIService:
    cfg = {
        "tasks": {
            "classify": {
                "model": "groq/qwen/qwen3.8-27b",
                "provider": provider,
                "shadow_jev": shadow,
                "temperature": 0,
            },
            "extract": {"model": "groq/openai/gpt-oss-120b", "temperature": 0},
            "summarize": {"model": "groq/openai/gpt-oss-120b", "temperature": 0},
            "parse_enrichment": {"model": "groq/openai/gpt-oss-120b", "temperature": 0},
        },
        "jev": {"model": "jev-1.13.0", "endpoint": "https://jev.example/decide", "noul_threshold": 0.7},
    }
    settings = SimpleNamespace(
        openai_api_key="",
        anthropic_api_key="",
        gemini_api_key="",
        groq_api_key="",
        jev_api_key="jv_test",
        groq_free=True,
        redis_url="redis://localhost:6379/0",
        load_llm_config=lambda: cfg,
    )
    return LiteLLMAIService(settings)


def test_jev_provider_does_not_use_groq_limiter():
    svc = _service("jev")
    email = EmailContext(subject="Quote please", body_text="Please quote.", from_email="a@b.in")
    payload = {
        "model": "jev-1.13.0",
        "answers": {
            "primary_category": {"choice": "RFQ", "confidence": 0.9, "probabilities": {"RFQ": 0.9}},
            "business_intent": {"choice": "request_quotation", "confidence": 0.8},
            "urgency": {"choice": "MEDIUM", "confidence": 0.5},
            "customer_or_supplier": {"choice": "customer", "confidence": 0.5},
            "action_required": {"noul": 0.9},
            "is_follow_up": {"noul": 0.1},
            "is_reply_to_existing": {"noul": 0.1},
        },
    }
    response = MagicMock()
    response.status_code = 200
    response.json.return_value = payload
    with (
        patch("app.ai.jev.httpx.post", return_value=response) as post,
        patch("app.ai.groq_rate_limit.maybe_wait_for_groq") as wait,
    ):
        result = svc.classify(email)
    assert result.primary_category == "RFQ"
    assert result.model_ref == "jev-1.13.0"
    post.assert_called_once()
    wait.assert_not_called()
    # Request must not be a Groq chat completion.
    sent = post.call_args.kwargs["json"]
    assert sent["model"] == "jev-1.13.0"
    assert "questions" in sent


def test_shadow_keeps_chat_result_for_the_gate():
    svc = _service("litellm", shadow=True)
    email = EmailContext(raw_email_id="raw-1", subject="Quote", body_text="Please quote.")
    from app.schemas.ai_contracts import ClassificationResult

    chat = ClassificationResult(
        primary_category="INQUIRY",
        confidence=0.99,
        business_intent="request_information",
        model_ref="groq/qwen/qwen3.8-27b",
    )
    jev = ClassificationResult(
        primary_category="RFQ",
        confidence=0.8,
        business_intent="request_quotation",
        model_ref="jev-1.13.0",
    )
    with (
        patch.object(svc, "_classify_litellm", return_value=chat),
        patch.object(svc, "_classify_jev", return_value=jev),
        patch("app.ai.groq_rate_limit.maybe_wait_for_groq") as wait,
    ):
        result = svc.classify(email)
    assert result.primary_category == "INQUIRY"
    assert result.model_ref.startswith("groq/")
    wait.assert_not_called()


def test_shadow_report_does_not_flip_on_small_or_weak_sample():
    small = [ShadowRow(gold="RFQ", qwen="RFQ", jev="RFQ")] * 4
    report = evaluate_shadow(small)
    assert report.flip_gate is False
    assert report.n == 4

    weak = [ShadowRow(gold="RFQ", qwen="RFQ", jev="INFORMATION")] * MIN_SAMPLE
    weak_report = evaluate_shadow(weak)
    assert weak_report.flip_gate is False
    assert weak_report.jev_accuracy == 0.0


def test_shadow_report_recommends_flip_only_at_bar():
    rows = [ShadowRow(gold="RFQ", qwen="INQUIRY", jev="RFQ")] * MIN_SAMPLE
    report = evaluate_shadow(rows)
    assert report.flip_gate is True
    assert report.jev_accuracy == 1.0
    assert report.qwen_accuracy == 0.0


def test_generation_tasks_stay_on_chat_models():
    cfg_path = __import__("pathlib").Path(__file__).resolve().parents[2] / "config" / "llm_config.yml"
    cfg = yaml.safe_load(cfg_path.read_text())
    tasks = cfg["tasks"]
    for name in ("extract", "summarize", "parse_enrichment", "extract_commitments"):
        assert str(tasks[name]["model"]).startswith("groq/")
    assert tasks["classify"]["provider"] == "litellm"
    assert tasks["classify"]["shadow_jev"] is False
    assert cfg["jev"]["model"] == "jev-1.13.0"


def test_jev_429_is_rate_limit_error():
    from app.ai.jev import JevClient

    client = JevClient(api_key="jv_test", endpoint="https://jev.example/decide", criteria=load_criteria())
    response = MagicMock()
    response.status_code = 429
    response.text = "slow down"
    request = httpx.Request("POST", "https://jev.example/decide")
    response.raise_for_status.side_effect = httpx.HTTPStatusError("429", request=request, response=response)
    with patch("app.ai.jev.httpx.post", return_value=response):
        try:
            client.classify(EmailContext(subject="x", body_text="y"))
            raised = None
        except Exception as exc:
            raised = exc
    assert raised is not None
    assert "rate_limit" in str(raised)
