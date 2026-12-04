"""Groq free-tier → Gemini fallback_model overflow."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from app.ai.groq_rate_limit import RateLimitWaitError
from app.ai.service import LiteLLMAIService


def _svc(**task_extra) -> LiteLLMAIService:
    classify = {
        "model": "groq/qwen/qwen3.8-27b",
        "provider": "litellm",
        "temperature": 0,
        "fallback_model": "gemini/gemini-3.1-flash-lite",
        "fallback_on": "groq_rate_limit",
        "fallback_wait_seconds": 3,
        **task_extra,
    }
    cfg = {
        "tasks": {
            "classify": classify,
            "extract": {"model": "groq/openai/gpt-oss-120b", "temperature": 0},
        },
        "groq_rate_limits": {"max_wait_seconds": 90},
    }
    settings = SimpleNamespace(
        openai_api_key="",
        anthropic_api_key="",
        gemini_api_key="gem-test-key",
        groq_api_key="gsk-test",
        groq_api_keys=["gsk-test"],
        groq_api_keys_interactive=["gsk-enrich"],
        groq_api_keys_fallback=["gsk-fallback"],
        jev_api_key="",
        groq_free=True,
        redis_url="redis://localhost:6379/0",
        load_llm_config=lambda: cfg,
    )
    return LiteLLMAIService(settings)


def _fake_response(text: str = '{"ok":true}'):
    msg = MagicMock()
    msg.content = text
    choice = MagicMock()
    choice.message = msg
    resp = MagicMock()
    resp.choices = [choice]
    return resp


def test_overflow_to_gemini_when_groq_rate_limited():
    svc = _svc()
    with (
        patch(
            "app.ai.groq_rate_limit.maybe_wait_for_groq",
            side_effect=RateLimitWaitError("tpm", retry_after=40, dimension="tpm"),
        ),
        patch("litellm.completion", return_value=_fake_response("fallback-json")) as completion,
    ):
        text, model = svc._complete("classify", "sys", "user")
    assert text == "fallback-json"
    assert model == "gemini/gemini-3.1-flash-lite"
    assert completion.call_args.kwargs["model"] == "gemini/gemini-3.1-flash-lite"
    # Gemini 3.x rejects temperature — must omit, not send 0/1.0.
    assert "temperature" not in completion.call_args.kwargs
    assert completion.call_args.kwargs.get("drop_params") is True
    assert completion.call_count == 1


def test_uses_groq_when_slot_available():
    svc = _svc()
    with (
        patch("app.ai.groq_rate_limit.maybe_wait_for_groq", return_value="gsk-test") as wait,
        patch("litellm.completion", return_value=_fake_response("primary-json")) as completion,
    ):
        text, model = svc._complete("classify", "sys", "user")
    assert text == "primary-json"
    assert model == "groq/qwen/qwen3.8-27b"
    assert wait.call_args.kwargs.get("max_wait_seconds") == 3.0
    assert wait.call_args.kwargs.get("api_keys") == ["gsk-test"]
    assert completion.call_args.kwargs["model"] == "groq/qwen/qwen3.8-27b"
    assert completion.call_args.kwargs["api_key"] == "gsk-test"


def test_enrichment_uses_interactive_groq_pool():
    cfg = {
        "tasks": {
            "parse_enrichment": {
                "model": "groq/openai/gpt-oss-120b",
                "temperature": 0,
                "groq_pool": "interactive",
                "fallback_model": "gemini/gemini-3.8-flash",
                "fallback_on": "groq_rate_limit",
                "fallback_wait_seconds": 3,
            },
            "classify": {"model": "groq/qwen/qwen3.8-27b", "temperature": 0},
        },
        "groq_rate_limits": {"max_wait_seconds": 90},
    }
    settings = SimpleNamespace(
        openai_api_key="",
        anthropic_api_key="",
        gemini_api_key="gem-test-key",
        groq_api_key="gsk-test",
        groq_api_keys=["gsk-test"],
        groq_api_keys_interactive=["gsk-enrich"],
        groq_api_keys_fallback=["gsk-fallback"],
        jev_api_key="",
        groq_free=True,
        redis_url="redis://localhost:6379/0",
        load_llm_config=lambda: cfg,
    )
    svc = LiteLLMAIService(settings)
    with (
        patch("app.ai.groq_rate_limit.maybe_wait_for_groq", return_value="gsk-enrich") as wait,
        patch("litellm.completion", return_value=_fake_response('{"ok":true}')),
    ):
        svc._complete("parse_enrichment", "sys", "user")
    assert wait.call_args.kwargs.get("api_keys") == ["gsk-enrich"]


def test_overflow_on_provider_429_after_reserve():
    svc = _svc()
    with (
        patch("app.ai.groq_rate_limit.maybe_wait_for_groq", return_value="gsk-test"),
        patch(
            "litellm.completion",
            side_effect=[
                RuntimeError("RateLimitError: rate_limit_exceeded"),
                _fake_response("after-429"),
            ],
        ) as completion,
    ):
        text, model = svc._complete("classify", "sys", "user")
    assert text == "after-429"
    assert model == "gemini/gemini-3.1-flash-lite"
    assert completion.call_count == 2


def test_groq_fallback_uses_dedicated_fallback_key():
    svc = _svc(fallback_model="groq/openai/gpt-oss-20b")
    wait = MagicMock(
        side_effect=[
            RateLimitWaitError("tpm", retry_after=40, dimension="tpm"),
            "gsk-fallback",
        ]
    )
    with (
        patch("app.ai.groq_rate_limit.maybe_wait_for_groq", wait),
        patch("litellm.completion", return_value=_fake_response("fb-json")) as completion,
    ):
        text, model = svc._complete("classify", "sys", "user")
    assert text == "fb-json"
    assert model == "groq/openai/gpt-oss-20b"
    assert wait.call_count == 2
    assert wait.call_args_list[1].kwargs.get("api_keys") == ["gsk-fallback"]
    assert completion.call_args.kwargs["api_key"] == "gsk-fallback"
    assert completion.call_args.kwargs["model"] == "groq/openai/gpt-oss-20b"


def test_no_overflow_without_gemini_key_raises():
    svc = _svc()
    svc.settings.gemini_api_key = ""
    with (
        patch(
            "app.ai.groq_rate_limit.maybe_wait_for_groq",
            side_effect=RateLimitWaitError("tpm", retry_after=40, dimension="tpm"),
        ),
        patch.dict("os.environ", {"GEMINI_API_KEY": "", "GOOGLE_API_KEY": ""}, clear=False),
        pytest.raises(RuntimeError, match="rate_limit"),
    ):
        svc._complete("classify", "sys", "user")


def test_prompt_cache_falls_back_when_storage_quota_zero():
    svc = _svc(prompt_cache=True)
    calls: list[dict] = []

    def completion(**kwargs):
        calls.append(kwargs)
        content = kwargs["messages"][0]["content"]
        if isinstance(content, list):
            raise RuntimeError(
                "GeminiException - TotalCachedContentStorageTokensPerModelFreeTier "
                "limit exceeded: limit=0, RESOURCE_EXHAUSTED"
            )
        return _fake_response("no-cache-ok")

    with (
        patch(
            "app.ai.groq_rate_limit.maybe_wait_for_groq",
            side_effect=RateLimitWaitError("tpm", retry_after=40, dimension="tpm"),
        ),
        patch("litellm.completion", side_effect=completion),
    ):
        text, model = svc._complete("classify", "big-system-prompt", "user")
    assert text == "no-cache-ok"
    assert model == "gemini/gemini-3.1-flash-lite"
    assert len(calls) == 2
    assert isinstance(calls[0]["messages"][0]["content"], list)
    assert isinstance(calls[1]["messages"][0]["content"], str)
