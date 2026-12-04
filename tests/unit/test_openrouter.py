"""OpenRouter provider wiring + prompt-cache / sticky session behaviour."""

from __future__ import annotations

import os
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from app.ai.service import LiteLLMAIService, _export_api_keys_to_environ, _has_api_keys
from app.core.config import Settings


def _fake_response(text: str = '{"ok":true}'):
    msg = MagicMock()
    msg.content = text
    choice = MagicMock()
    choice.message = msg
    resp = MagicMock()
    resp.choices = [choice]
    return resp


def _svc(**task_extra) -> LiteLLMAIService:
    classify = {
        "model": "openrouter/anthropic/claude-sonnet-4.5",
        "provider": "litellm",
        "temperature": 0,
        **task_extra,
    }
    cfg = {
        "tasks": {
            "classify": classify,
            "extract": {"model": "openrouter/openai/gpt-4.1-mini", "temperature": 0},
        }
    }
    settings = SimpleNamespace(
        openai_api_key="",
        anthropic_api_key="",
        gemini_api_key="",
        openrouter_api_key="or-test-key",
        openrouter_http_referer="https://example.test",
        openrouter_app_title="WCT Test",
        groq_api_key="",
        groq_api_keys=[],
        groq_api_keys_interactive=[],
        groq_api_keys_fallback=[],
        jev_api_key="",
        groq_free=False,
        redis_url="redis://localhost:6379/0",
        load_llm_config=lambda: cfg,
    )
    return LiteLLMAIService(settings)


def test_can_call_openrouter_with_key():
    svc = _svc()
    assert svc._can_call_model("openrouter/openai/gpt-4.1-mini") is True
    svc.settings.openrouter_api_key = ""
    with patch.dict("os.environ", {"OPENROUTER_API_KEY": ""}, clear=False):
        assert svc._can_call_model("openrouter/openai/gpt-4.1-mini") is False


def test_openrouter_prompt_cache_default_on():
    assert LiteLLMAIService._wants_prompt_cache("openrouter/anthropic/claude-sonnet-4.5", {}) is True
    assert (
        LiteLLMAIService._wants_prompt_cache(
            "openrouter/anthropic/claude-sonnet-4.5", {"prompt_cache": False}
        )
        is False
    )
    assert LiteLLMAIService._wants_prompt_cache("gemini/gemini-2.5-flash", {}) is False
    assert (
        LiteLLMAIService._wants_prompt_cache("gemini/gemini-2.5-flash", {"prompt_cache": True})
        is True
    )


def test_openrouter_cache_ttl_normalized():
    cc = LiteLLMAIService._cache_control_for_model(
        "openrouter/anthropic/claude-sonnet-4.5", "3600s"
    )
    assert cc == {"type": "ephemeral", "ttl": "1h"}
    cc5 = LiteLLMAIService._cache_control_for_model(
        "openrouter/anthropic/claude-sonnet-4.5", "5m"
    )
    assert cc5 == {"type": "ephemeral"}
    # gpt-oss / Qwen: ephemeral only (no 1h ttl — some hosts ignore breakpoints with ttl).
    assert LiteLLMAIService._cache_control_for_model(
        "openrouter/openai/gpt-oss-120b", "3600s"
    ) == {"type": "ephemeral"}


def test_openrouter_completion_sends_cache_and_session():
    svc = _svc()
    with (
        patch("app.ai.groq_rate_limit.maybe_wait_for_groq", return_value=None),
        patch("litellm.completion", return_value=_fake_response("or-json")) as completion,
    ):
        text, model = svc._complete("classify", "stable-system-prompt", "user-payload")
    assert text == "or-json"
    assert model == "openrouter/anthropic/claude-sonnet-4.5"
    kwargs = completion.call_args.kwargs
    assert kwargs["api_key"] == "or-test-key"
    assert kwargs["extra_headers"]["HTTP-Referer"] == "https://example.test"
    assert kwargs["extra_headers"]["X-Title"] == "WCT Test"
    assert kwargs["extra_body"]["session_id"] == "wct-classify"
    assert kwargs["extra_body"]["prompt_cache_key"] == "wct-classify"
    # Anthropic routes keep top-level + content-block cache_control.
    assert kwargs["extra_body"]["cache_control"]["type"] == "ephemeral"
    assert kwargs["extra_body"]["provider"]["order"][0] == "Near AI"
    assert "AkashML" in kwargs["extra_body"]["provider"]["ignore"]
    content = kwargs["messages"][0]["content"]
    assert isinstance(content, list)
    assert content[0]["cache_control"]["ttl"] == "1h"


def test_openrouter_gpt_oss_skips_toplevel_cache_control():
    svc = _svc(model="openrouter/openai/gpt-oss-120b")
    with (
        patch("app.ai.groq_rate_limit.maybe_wait_for_groq", return_value=None),
        patch("litellm.completion", return_value=_fake_response("or-json")) as completion,
    ):
        svc._complete("classify", "stable-system-prompt", "user-payload")
    kwargs = completion.call_args.kwargs
    assert "cache_control" not in kwargs["extra_body"]
    content = kwargs["messages"][0]["content"]
    assert content[0]["cache_control"] == {"type": "ephemeral"}
    assert kwargs["extra_body"]["provider"]["ignore"] == list(
        LiteLLMAIService._OPENROUTER_CACHE_PROVIDER_IGNORE
    )


def test_openrouter_prompt_cache_false_keeps_sticky_session():
    svc = _svc(prompt_cache=False)
    with (
        patch("app.ai.groq_rate_limit.maybe_wait_for_groq", return_value=None),
        patch("litellm.completion", return_value=_fake_response("or-json")) as completion,
    ):
        svc._complete("classify", "sys", "user")
    kwargs = completion.call_args.kwargs
    assert isinstance(kwargs["messages"][0]["content"], str)
    assert "cache_control" not in kwargs["extra_body"]
    assert kwargs["extra_body"]["session_id"] == "wct-classify"
    assert "provider" in kwargs["extra_body"]


def test_export_and_has_openrouter_key(monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    settings = Settings(
        openrouter_api_key="sk-or-v1-test",
        openai_api_key="",
        anthropic_api_key="",
        gemini_api_key="",
        groq_api_key="",
    )
    assert _has_api_keys(settings) is True
    _export_api_keys_to_environ(settings)
    assert os.environ.get("OPENROUTER_API_KEY") == "sk-or-v1-test"
