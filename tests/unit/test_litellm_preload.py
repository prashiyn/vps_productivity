"""LiteLLM first-import must be serialized (FastAPI thread pool / Celery)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed


def test_ensure_litellm_is_idempotent_and_thread_safe():
    from app.ai import service as ai_service

    # Reset so this test exercises the real import path when possible.
    ai_service._litellm_mod = None

    def _load(_i: int):
        return ai_service.ensure_litellm()

    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = [pool.submit(_load, i) for i in range(16)]
        mods = [f.result() for f in as_completed(futures)]

    assert all(m is mods[0] for m in mods)
    assert ai_service.ensure_litellm() is mods[0]
