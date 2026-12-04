"""Redis-backed Groq free-tier rate limiter (RPM / RPD / TPM / TPD).

Enabled only when Settings.groq_free is true and the LiteLLM model id is
`groq/...`. Limits come from config/llm_config.yml → groq_rate_limits so ops
can update quotas without code changes.

Multiple keys (GROQ_API_KEY, GROQ_API_KEY1, GROQ_API_KEY2, …) each get
their own Redis buckets so free-tier accounts can run in parallel (~N× throughput).
"""

from __future__ import annotations

import hashlib
import logging
import time
import uuid
from dataclasses import dataclass
from typing import Any, Protocol

logger = logging.getLogger(__name__)

# Sliding windows (seconds)
_WINDOW_MINUTE = 60
_WINDOW_DAY = 86_400

# Lua: atomically prune, check RPM/RPD/TPM/TPD, reserve one request + est tokens.
# KEYS[1]=rpm KEYS[2]=rpd KEYS[3]=tpm KEYS[4]=tpd
# ARGV: now, member, est_tokens, rpm_lim, rpd_lim, tpm_lim, tpd_lim, minute, day
_ACQUIRE_LUA = """
local now = tonumber(ARGV[1])
local member = ARGV[2]
local est = tonumber(ARGV[3])
local rpm_lim = tonumber(ARGV[4])
local rpd_lim = tonumber(ARGV[5])
local tpm_lim = tonumber(ARGV[6])
local tpd_lim = tonumber(ARGV[7])
local win_m = tonumber(ARGV[8])
local win_d = tonumber(ARGV[9])

redis.call('ZREMRANGEBYSCORE', KEYS[1], 0, now - win_m)
redis.call('ZREMRANGEBYSCORE', KEYS[2], 0, now - win_d)
redis.call('ZREMRANGEBYSCORE', KEYS[3], 0, now - win_m)
redis.call('ZREMRANGEBYSCORE', KEYS[4], 0, now - win_d)

local rpm = redis.call('ZCARD', KEYS[1])
local rpd = redis.call('ZCARD', KEYS[2])

local function sum_tokens(key)
  local vals = redis.call('ZRANGE', key, 0, -1)
  local s = 0
  for i, v in ipairs(vals) do
    local t = string.match(v, ':(%d+)$')
    if t then s = s + tonumber(t) end
  end
  return s
end

local tpm = sum_tokens(KEYS[3])
local tpd = sum_tokens(KEYS[4])

if rpm_lim > 0 and rpm >= rpm_lim then
  local oldest = redis.call('ZRANGE', KEYS[1], 0, 0, 'WITHSCORES')
  local wait = win_m
  if oldest[2] then wait = math.max(0.05, (tonumber(oldest[2]) + win_m) - now) end
  return {0, wait, 'rpm', rpm, tpm}
end
if rpd_lim > 0 and rpd >= rpd_lim then
  local oldest = redis.call('ZRANGE', KEYS[2], 0, 0, 'WITHSCORES')
  local wait = win_d
  if oldest[2] then wait = math.max(1, (tonumber(oldest[2]) + win_d) - now) end
  return {0, wait, 'rpd', rpd, tpd}
end
if tpm_lim > 0 and (tpm + est) > tpm_lim then
  local oldest = redis.call('ZRANGE', KEYS[3], 0, 0, 'WITHSCORES')
  local wait = win_m
  if oldest[2] then wait = math.max(0.05, (tonumber(oldest[2]) + win_m) - now) end
  return {0, wait, 'tpm', tpm, est}
end
if tpd_lim > 0 and (tpd + est) > tpd_lim then
  local oldest = redis.call('ZRANGE', KEYS[4], 0, 0, 'WITHSCORES')
  local wait = win_d
  if oldest[2] then wait = math.max(1, (tonumber(oldest[2]) + win_d) - now) end
  return {0, wait, 'tpd', tpd, est}
end

local tok_member = member .. ':' .. tostring(est)
redis.call('ZADD', KEYS[1], now, member)
redis.call('ZADD', KEYS[2], now, member)
redis.call('ZADD', KEYS[3], now, tok_member)
redis.call('ZADD', KEYS[4], now, tok_member)
redis.call('EXPIRE', KEYS[1], win_m + 5)
redis.call('EXPIRE', KEYS[2], win_d + 5)
redis.call('EXPIRE', KEYS[3], win_m + 5)
redis.call('EXPIRE', KEYS[4], win_d + 5)
return {1, 0, 'ok', rpm + 1, tpm + est}
"""

# Reserve the next send time so workers share one cadence instead of bursting.
# KEYS[1] = next timestamp. ARGV: now, gap seconds.
_PACE_LUA = """
local now = tonumber(ARGV[1])
local gap = tonumber(ARGV[2])
local nxt = tonumber(redis.call('GET', KEYS[1]) or '0')
if now < nxt then
  return {0, nxt - now}
end
local until_ts = now + gap
redis.call('SET', KEYS[1], until_ts, 'EX', math.ceil(gap) + 5)
return {1, 0}
"""


@dataclass(frozen=True)
class GroqModelLimits:
    rpm: int = 30
    rpd: int = 1000
    tpm: int = 8000
    tpd: int = 200_000


class RateLimitWaitError(Exception):
    """Could not acquire a slot within max wait — treat as transient LLM error."""

    def __init__(self, message: str, *, retry_after: float, dimension: str):
        super().__init__(message)
        self.retry_after = retry_after
        self.dimension = dimension


class RedisZSet(Protocol):
    def eval(self, script: str, numkeys: int, *keys_and_args: Any) -> Any: ...
    def incr(self, name: str) -> int: ...


def strip_groq_prefix(model: str) -> str:
    """LiteLLM id `groq/qwen/...` → `qwen/...` for limit lookup."""
    m = (model or "").strip()
    if m.startswith("groq/"):
        return m[5:]
    return m


def is_groq_model(model: str) -> bool:
    return (model or "").strip().lower().startswith("groq/")


def api_key_slot(api_key: str) -> str:
    """Stable short id for Redis keys — never log the raw secret."""
    return hashlib.sha256((api_key or "").encode("utf-8")).hexdigest()[:12]


def collect_groq_keys(*keys: str | None) -> list[str]:
    """Dedupe non-empty Groq keys preserving order."""
    out: list[str] = []
    seen: set[str] = set()
    for raw in keys:
        k = (raw or "").strip()
        if not k or k in seen:
            continue
        seen.add(k)
        out.append(k)
    return out


def limits_for_model(llm_config: dict[str, Any] | None, model: str) -> GroqModelLimits:
    """Resolve limits from llm_config.yml groq_rate_limits section."""
    section = (llm_config or {}).get("groq_rate_limits") or {}
    defaults = section.get("defaults") or {}
    models = section.get("models") or {}
    key = strip_groq_prefix(model)
    entry = models.get(key) or models.get(model) or {}
    safety = float(section.get("safety_factor", 0.9) or 0.9)
    safety = max(0.1, min(1.0, safety))

    def _int(src: dict, name: str, fallback: int) -> int:
        raw = src.get(name, defaults.get(name, fallback))
        try:
            return max(0, int(raw))
        except (TypeError, ValueError):
            return fallback

    rpm = _int(entry, "rpm", 30)
    rpd = _int(entry, "rpd", 1000)
    tpm = _int(entry, "tpm", 8000)
    tpd = _int(entry, "tpd", 200_000)
    return GroqModelLimits(
        rpm=max(1, int(rpm * safety)) if rpm else 0,
        rpd=max(1, int(rpd * safety)) if rpd else 0,
        tpm=max(1, int(tpm * safety)) if tpm else 0,
        tpd=max(1, int(tpd * safety)) if tpd else 0,
    )


def pace_gap_seconds(limits: GroqModelLimits, estimated_tokens: int) -> tuple[float, str]:
    """Steady spacing that stays inside both RPM and TPM."""
    rpm_gap = (60.0 / limits.rpm) if limits.rpm else 0.0
    tokens = max(1, int(estimated_tokens))
    if limits.tpm and tokens >= limits.tpm:
        return 60.0, "tpm"
    tpm_gap = (60.0 * tokens / limits.tpm) if limits.tpm else 0.0
    if tpm_gap >= rpm_gap and tpm_gap > 0:
        return tpm_gap, "tpm"
    if rpm_gap > 0:
        return rpm_gap, "rpm"
    return 0.05, "rpm"


def estimate_tokens(system: str, user: str) -> int:
    """Cheap char heuristic (~4 chars/token) + small overhead; prefer over-estimate."""
    chars = len(system or "") + len(user or "")
    return max(64, (chars // 4) + 48)


def _redis_client(redis_url: str) -> Any:
    import redis

    return redis.Redis.from_url(redis_url, decode_responses=True)


def _try_reserve_on_slot(
    client: Any,
    *,
    model_key: str,
    slot: str,
    estimated_tokens: int,
    limits: GroqModelLimits,
    gap: float,
) -> tuple[bool, float, str]:
    """One non-blocking attempt on a single API-key slot. Returns (ok, wait, dimension)."""
    prefix = f"wct:groq:rl:{slot}:{model_key}"
    now = time.time()
    paced = client.eval(_PACE_LUA, 1, f"{prefix}:next", str(now), str(gap))
    if paced and int(paced[0]) == 0:
        wait = float(paced[1]) if len(paced) > 1 else gap
        return False, wait, "pace"

    member = uuid.uuid4().hex
    keys = [f"{prefix}:rpm", f"{prefix}:rpd", f"{prefix}:tpm", f"{prefix}:tpd"]
    result = client.eval(
        _ACQUIRE_LUA,
        4,
        keys[0],
        keys[1],
        keys[2],
        keys[3],
        str(now),
        member,
        str(estimated_tokens),
        str(limits.rpm),
        str(limits.rpd),
        str(limits.tpm),
        str(limits.tpd),
        str(_WINDOW_MINUTE),
        str(_WINDOW_DAY),
    )
    ok = int(result[0]) if result else 0
    if ok == 1:
        return True, 0.0, "ok"
    wait = float(result[1]) if result and len(result) > 1 else gap
    dimension = str(result[2]) if result and len(result) > 2 else "window"
    return False, wait, dimension


def acquire_across_keys(
    *,
    redis_url: str,
    model: str,
    estimated_tokens: int,
    limits: GroqModelLimits,
    api_keys: list[str],
    max_wait_seconds: float = 90.0,
    redis_client: Any | None = None,
) -> str:
    """Reserve a slot on the freest key. Returns the api_key to pass to LiteLLM."""
    if not api_keys:
        raise RateLimitWaitError(
            "No Groq API keys configured",
            retry_after=60.0,
            dimension="keys",
        )
    model_key = strip_groq_prefix(model)
    client = redis_client or _redis_client(redis_url)
    deadline = time.monotonic() + max(1.0, max_wait_seconds)
    est = max(1, int(estimated_tokens))
    if limits.tpm and est > limits.tpm:
        logger.warning(
            "groq estimate %s tokens exceeds TPM %s for %s; this call consumes the full minute per key",
            est,
            limits.tpm,
            model_key,
        )
        est = limits.tpm
    gap, gap_reason = pace_gap_seconds(limits, est)

    while True:
        best_wait = None
        best_dim = gap_reason
        for idx, api_key in enumerate(api_keys):
            slot = api_key_slot(api_key)
            ok, wait, dim = _try_reserve_on_slot(
                client,
                model_key=model_key,
                slot=slot,
                estimated_tokens=est,
                limits=limits,
                gap=gap,
            )
            if ok:
                logger.info(
                    "groq reserved model=%s key_index=%s slot=%s est_tokens=%s gap=%.2fs(%s)",
                    model_key,
                    idx,
                    slot,
                    est,
                    gap,
                    gap_reason,
                )
                return api_key
            if best_wait is None or wait < best_wait:
                best_wait = wait
                best_dim = dim

        _sleep_for_slot(
            best_wait if best_wait is not None else gap,
            deadline=deadline,
            model=model_key,
            dimension=best_dim,
            detail=f"keys={len(api_keys)} pace={gap:.2f}s",
        )


def acquire_groq_slot(
    *,
    redis_url: str,
    model: str,
    estimated_tokens: int,
    limits: GroqModelLimits,
    max_wait_seconds: float = 90.0,
    redis_client: Any | None = None,
    api_key: str | None = None,
) -> str:
    """Back-compat single-bucket acquire. Prefer acquire_across_keys for multi-key."""
    keys_list = [api_key or "default"]
    return acquire_across_keys(
        redis_url=redis_url,
        model=model,
        estimated_tokens=estimated_tokens,
        limits=limits,
        api_keys=keys_list,
        max_wait_seconds=max_wait_seconds,
        redis_client=redis_client,
    )


def pick_key_round_robin(
    *,
    redis_url: str,
    api_keys: list[str],
    redis_client: Any | None = None,
) -> str | None:
    """When rate limiting is off, still spread load across keys."""
    if not api_keys:
        return None
    if len(api_keys) == 1:
        return api_keys[0]
    client = redis_client or _redis_client(redis_url)
    n = int(client.incr("wct:groq:rr") or 1)
    return api_keys[(n - 1) % len(api_keys)]


def _sleep_for_slot(
    wait: float,
    *,
    deadline: float,
    model: str,
    dimension: str,
    detail: str,
) -> None:
    """Sleep the real time until a slot opens. No fixed 5s poll."""
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise RateLimitWaitError(
            f"Groq free-tier rate limit ({dimension}) for {model}; retry after ~{wait:.0f}s",
            retry_after=wait,
            dimension=dimension,
        )
    sleep_for = min(max(0.05, wait), remaining)
    logger.info(
        "groq rate limit wait model=%s dimension=%s sleep=%.2fs (%s)",
        model,
        dimension,
        sleep_for,
        detail,
    )
    time.sleep(sleep_for)


def select_groq_api_key(
    *,
    enabled: bool,
    redis_url: str,
    model: str,
    system: str,
    user: str,
    llm_config: dict[str, Any] | None,
    api_keys: list[str],
    max_wait_seconds: float | None = None,
) -> str | None:
    """Pick a Groq key (rate-limited when enabled). None if not a groq model."""
    if not is_groq_model(model):
        return None
    keys = collect_groq_keys(*api_keys)
    if not keys:
        return None
    if not enabled:
        return pick_key_round_robin(redis_url=redis_url, api_keys=keys)

    limits = limits_for_model(llm_config, model)
    section = (llm_config or {}).get("groq_rate_limits") or {}
    wait_cap = max_wait_seconds
    if wait_cap is None:
        try:
            wait_cap = float(section.get("max_wait_seconds", 90))
        except (TypeError, ValueError):
            wait_cap = 90.0
    est = estimate_tokens(system, user)
    return acquire_across_keys(
        redis_url=redis_url,
        model=model,
        estimated_tokens=est,
        limits=limits,
        api_keys=keys,
        max_wait_seconds=wait_cap,
    )


def maybe_wait_for_groq(
    *,
    enabled: bool,
    redis_url: str,
    model: str,
    system: str,
    user: str,
    llm_config: dict[str, Any] | None,
    max_wait_seconds: float | None = None,
    api_keys: list[str] | None = None,
) -> str | None:
    """Wait for a free-tier slot and return the api_key to use (or None)."""
    return select_groq_api_key(
        enabled=enabled,
        redis_url=redis_url,
        model=model,
        system=system,
        user=user,
        llm_config=llm_config,
        api_keys=api_keys or [],
        max_wait_seconds=max_wait_seconds,
    )
