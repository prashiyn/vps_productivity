"""Groq free-tier rate limit helper (config resolution + Redis acquire)."""

from __future__ import annotations

import time
from typing import Any

import pytest

from app.ai.groq_rate_limit import (
    RateLimitWaitError,
    acquire_across_keys,
    acquire_groq_slot,
    api_key_slot,
    collect_groq_keys,
    estimate_tokens,
    is_groq_model,
    limits_for_model,
    strip_groq_prefix,
)


CFG = {
    "groq_rate_limits": {
        "safety_factor": 1.0,
        "max_wait_seconds": 2,
        "defaults": {"rpm": 30, "rpd": 1000, "tpm": 8000, "tpd": 200000},
        "models": {
            "qwen/qwen3.8-27b": {"rpm": 2, "rpd": 100, "tpm": 5000, "tpd": 100000},
        },
    }
}


def test_strip_and_detect_groq():
    assert is_groq_model("groq/qwen/qwen3.8-27b")
    assert not is_groq_model("openai/gpt-4o")
    assert strip_groq_prefix("groq/qwen/qwen3.8-27b") == "qwen/qwen3.8-27b"


def test_limits_from_config():
    lim = limits_for_model(CFG, "groq/qwen/qwen3.8-27b")
    assert lim.rpm == 2
    assert lim.tpm == 5000
    # Unknown model falls back to defaults
    other = limits_for_model(CFG, "groq/openai/gpt-oss-120b")
    assert other.rpm == 30


def test_limits_safety_factor():
    cfg = {
        "groq_rate_limits": {
            "safety_factor": 0.5,
            "defaults": {"rpm": 30, "rpd": 1000, "tpm": 8000, "tpd": 200000},
            "models": {},
        }
    }
    lim = limits_for_model(cfg, "groq/qwen/qwen3.8-27b")
    assert lim.rpm == 15
    assert lim.tpm == 4000


def test_pace_gap_rpm_when_tokens_are_small():
    from app.ai.groq_rate_limit import GroqModelLimits, pace_gap_seconds

    gap, reason = pace_gap_seconds(GroqModelLimits(rpm=30, rpd=1000, tpm=8000, tpd=200000), 100)
    assert reason == "rpm"
    assert gap == pytest.approx(2.0)


def test_pace_gap_tpm_dominates_large_prompt():
    from app.ai.groq_rate_limit import GroqModelLimits, pace_gap_seconds

    # Classifier prompt is ~7.4k tokens; free-tier TPM is 8k, so not every 2s.
    gap, reason = pace_gap_seconds(GroqModelLimits(rpm=30, rpd=1000, tpm=8000, tpd=200000), 7400)
    assert reason == "tpm"
    assert gap == pytest.approx(55.5)


def test_estimate_tokens_minimum():
    assert estimate_tokens("a", "b") >= 64


class _FakeRedis:
    """Minimal sorted-set redis for Lua-less unit path — we drive acquire via eval mock."""

    def __init__(self) -> None:
        self._calls = 0
        self._fail_n = 0
        self._rr = 0
        self.pace_ok_slots: set[str] | None = None  # None = all pace ok

    def fail_first(self, n: int) -> None:
        self._fail_n = n

    def incr(self, name: str) -> int:
        self._rr += 1
        return self._rr

    def eval(self, script: str, numkeys: int, *keys_and_args: Any) -> list:
        if "until_ts" in script:
            # KEYS[1] is pace key …:slot:model:next
            pace_key = str(keys_and_args[0]) if keys_and_args else ""
            if self.pace_ok_slots is not None:
                # Extract slot segment: wct:groq:rl:{slot}:{model}:next
                parts = pace_key.split(":")
                slot = parts[3] if len(parts) >= 5 else ""
                if slot not in self.pace_ok_slots:
                    return [0, 0.2]
            return [1, 0]
        self._calls += 1
        if self._calls <= self._fail_n:
            return [0, 0.05, "rpm", 2, 0]
        return [1, 0, "ok", 1, 100]


def test_acquire_waits_then_succeeds():
    fake = _FakeRedis()
    fake.fail_first(2)
    from app.ai.groq_rate_limit import GroqModelLimits

    member = acquire_groq_slot(
        redis_url="redis://unused",
        model="groq/qwen/qwen3.8-27b",
        estimated_tokens=100,
        limits=GroqModelLimits(rpm=2, rpd=100, tpm=5000, tpd=100000),
        max_wait_seconds=5,
        redis_client=fake,
    )
    assert member
    assert fake._calls == 3


def test_acquire_timeout_raises():
    fake = _FakeRedis()
    fake.fail_first(1000)
    from app.ai.groq_rate_limit import GroqModelLimits

    with pytest.raises(RateLimitWaitError) as exc:
        acquire_groq_slot(
            redis_url="redis://unused",
            model="groq/qwen/qwen3.8-27b",
            estimated_tokens=100,
            limits=GroqModelLimits(rpm=1, rpd=100, tpm=5000, tpd=100000),
            max_wait_seconds=0.2,
            redis_client=fake,
        )
    assert exc.value.dimension == "rpm"


def test_collect_groq_keys_dedupes():
    assert collect_groq_keys("a", "", "b", "a", None) == ["a", "b"]


def test_settings_includes_groq_api_key2_and_key3(monkeypatch):
    for name in list(__import__("os").environ):
        if name.startswith("GROQ_API_KEY") or name.startswith("GROA_API_KEY"):
            monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("GROQ_API_KEY", "primary-key")
    monkeypatch.setenv("GROQ_API_KEY1", "second-key")
    monkeypatch.setenv("GROQ_API_KEY2", "third-key")
    monkeypatch.setenv("GROQ_API_KEY3", "fourth-key")
    from app.core.config import Settings

    keys = Settings(
        _env_file=None,
        groq_api_key="primary-key",
        groq_api_key1="second-key",
        groq_api_key2="third-key",
        groq_api_key3="fourth-key",
    ).groq_api_keys
    assert keys == ["primary-key", "second-key", "third-key", "fourth-key"]


def test_enrichment_key_excluded_from_ingest_pool(monkeypatch):
    import os

    from app.core.config import Settings

    # Isolate from host/container GROQ_* env so pool math is deterministic.
    for name in list(os.environ):
        if name.startswith("GROQ_API_KEY") or name.startswith("GROA_API_KEY"):
            monkeypatch.delenv(name, raising=False)

    s = Settings(
        _env_file=None,
        groq_api_key="primary-key",
        groq_api_key1="second-key",
        groq_api_key_enrichment="enrich-key",
        groq_api_key_fallback="fallback-key",
    )
    assert s.groq_api_keys == ["primary-key", "second-key"]
    assert s.groq_api_keys_interactive == ["enrich-key"]
    assert s.groq_api_keys_fallback == ["fallback-key"]
    assert api_key_slot("secret-a") != api_key_slot("secret-b")


def test_acquire_across_keys_uses_second_when_first_paced():
    from app.ai.groq_rate_limit import GroqModelLimits

    keys = ["key-primary", "key-secondary"]
    fake = _FakeRedis()
    # Only the second key's pace slot is free.
    fake.pace_ok_slots = {api_key_slot(keys[1])}
    chosen = acquire_across_keys(
        redis_url="redis://unused",
        model="groq/qwen/qwen3.8-27b",
        estimated_tokens=100,
        limits=GroqModelLimits(rpm=30, rpd=1000, tpm=8000, tpd=200000),
        api_keys=keys,
        max_wait_seconds=5,
        redis_client=fake,
    )
    assert chosen == "key-secondary"
