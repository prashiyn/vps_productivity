"""AIService Protocol + LiteLLM / Mock implementations (docs/06 §5, docs/08, docs/09)."""

from __future__ import annotations

import json
import logging
import os
import re
import threading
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

# LiteLLM's first import is large and not safe under concurrent thread-pool
# imports (FastAPI sync routes + Celery). Concurrent `import litellm` can raise
# "deadlock detected by _ModuleLock('litellm.types.secret_managers.main')" and
# then LiteLLM's log filter cascades with KeyError('litellm').
_litellm_mod: Any | None = None
_litellm_lock = threading.Lock()


def ensure_litellm() -> Any:
    """Import and warm LiteLLM once, under a process-wide lock."""
    global _litellm_mod
    if _litellm_mod is not None:
        return _litellm_mod
    with _litellm_lock:
        if _litellm_mod is not None:
            return _litellm_mod
        # LiteLLM fetches model_prices_and_context_window.json from GitHub on
        # import. Docker egress to raw.githubusercontent.com often times out and
        # only affects spend estimates — never routing. Default to the bundled
        # map; set LITELLM_LOCAL_MODEL_COST_MAP=0 to allow the remote fetch.
        _local_map = os.environ.get("LITELLM_LOCAL_MODEL_COST_MAP", "").strip().lower()
        if _local_map in {"", "1", "true", "yes", "on"}:
            os.environ["LITELLM_LOCAL_MODEL_COST_MAP"] = "True"
        elif _local_map in {"0", "false", "no", "off"}:
            os.environ["LITELLM_LOCAL_MODEL_COST_MAP"] = "False"

        import litellm

        # Force the submodule that has deadlocked on concurrent first-use.
        import litellm.types.secret_managers.main  # noqa: F401

        try:
            litellm.suppress_debug_info = True
        except Exception:
            pass
        try:
            litellm.set_verbose = False
        except Exception:
            pass
        # Gemini 3.x (and some others) reject params like temperature; drop instead of failing.
        try:
            litellm.drop_params = True
        except Exception:
            pass
        logging.getLogger("LiteLLM").setLevel(logging.WARNING)
        logging.getLogger("litellm").setLevel(logging.WARNING)
        _litellm_mod = litellm
        return _litellm_mod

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
        """Deterministic enrichment for tests / offline — mirrors docs/06 §7.3 shape."""
        import re

        field_updates: list[dict] = []
        suggested_tasks: list[dict] = []
        commitments: list[dict] = []
        lower = text.lower()

        na = re.search(
            r"next[_ ]action\s*[:=]\s*(.+?)(?=\s+(?:due(?:_at)?|deadline|priority)\s*[:=]|[.!]\s|$)",
            text,
            re.I,
        )
        if na:
            field_updates.append(
                {
                    "field": "next_action",
                    "value": na.group(1).strip(" .")[:240],
                    "confidence": 0.9,
                }
            )
        due = re.search(r"(?:due(?:_at)?|deadline)\s*[:=]\s*(\d{4}-\d{2}-\d{2})", text, re.I)
        if due:
            field_updates.append({"field": "due_at", "value": due.group(1), "confidence": 0.95})
        quote_by = re.search(
            r"(?:quote|quotation)\s+(?:by|deadline)\s+(\d{4}-\d{2}-\d{2})",
            text,
            re.I,
        )
        if quote_by:
            field_updates.append(
                {
                    "field": "quotation_deadline",
                    "value": quote_by.group(1),
                    "confidence": 0.85,
                }
            )
        pri = re.search(r"priority\s*[:=]\s*(low|medium|high|critical)", text, re.I)
        if pri:
            field_updates.append(
                {"field": "priority", "value": pri.group(1).lower(), "confidence": 0.9}
            )
        tech = re.search(
            r"(?:technical[_ ]requirements|requirement)\s*[:=]\s*(.+?)(?=[.!]|$)",
            text,
            re.I,
        )
        if tech:
            field_updates.append(
                {
                    "field": "technical_requirements",
                    "value": tech.group(1).strip()[:500],
                    "confidence": 0.9,
                }
            )
        elif "automatic loading" in lower:
            field_updates.append(
                {
                    "field": "technical_requirements",
                    "value": "automatic loading",
                    "confidence": 0.85,
                }
            )
        hrs = re.search(r"(\d+\s*hrs?/day)", text, re.I)
        dims = re.search(r"(\d+\s*[×x]\s*\d+\s*[×x]\s*\d+\s*mm)", text, re.I)
        if hrs or dims:
            bits = [b.group(1) for b in (hrs, dims) if b]
            field_updates.append(
                {
                    "field": "technical_requirements",
                    "value": "; ".join(bits),
                    "confidence": 0.9,
                }
            )
        follow_due = None
        follow_m = re.search(
            r"follow[\s-]?ups?\s+(?:on\s+|by\s+|for\s+)?"
            r"(\d{4}-\d{2}-\d{2}|\d{1,2}\s+[A-Za-z]{3,9}\s+\d{4})",
            text,
            re.I,
        )
        if follow_m:
            raw_due = follow_m.group(1).strip()
            if re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw_due):
                follow_due = raw_due
            else:
                try:
                    from datetime import datetime as _dt

                    follow_due = _dt.strptime(raw_due, "%d %b %Y").date().isoformat()
                except ValueError:
                    try:
                        from datetime import datetime as _dt

                        follow_due = _dt.strptime(raw_due, "%d %B %Y").date().isoformat()
                    except ValueError:
                        follow_due = None
            if follow_due:
                field_updates.append(
                    {"field": "follow_up_at", "value": follow_due, "confidence": 0.9}
                )
                field_updates.append(
                    {
                        "field": "follow_up_note",
                        "value": text.strip()[:240],
                        "confidence": 0.85,
                    }
                )
        if "follow up" in lower or "follow-up" in lower:
            suggested_tasks.append(
                {"title": "Follow up on conversation", "due": follow_due}
            )
        if "automatic loading" in lower:
            suggested_tasks.append({"title": "Prepare automatic-loading concept", "due": None})
        if "quotation" in lower and ("scope" in lower or "update" in lower or "quote" in lower):
            if not any(t["title"] == "Update quotation scope" for t in suggested_tasks):
                suggested_tasks.append({"title": "Update quotation scope", "due": None})
        commit = re.search(
            r"we (?:will|shall|commit(?:ted)? to)\s+(.+?)(?:\s+by\s+(\d{4}-\d{2}-\d{2}))?(?=[.!]|$)",
            text,
            re.I,
        )
        if commit:
            commitments.append(
                {
                    "party": "vps",
                    "text": commit.group(1).strip()[:240],
                    "due": commit.group(2),
                }
            )
        elif quote_by:
            commitments.append(
                {"party": "vps", "text": "Send quotation", "due": quote_by.group(1)}
            )

        activity_type = "verbal_conversation"
        if "phone" in lower or "called" in lower or "call with" in lower:
            activity_type = "phone_call"
        elif "note:" in lower or lower.startswith("note "):
            activity_type = "note"

        return EnrichmentResult(
            activity_type=activity_type,
            summary=f"Note on {obj.object_code}: {text[:120]}",
            field_updates=field_updates,
            suggested_tasks=suggested_tasks,
            commitments=commitments,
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
        # Warm LiteLLM at construction so request threads never race first-import.
        ensure_litellm()

    def _task_cfg(self, task: str) -> dict[str, Any]:
        tasks = (self._llm_config or {}).get("tasks") or {}
        cfg = tasks.get(task) or {}
        if not cfg.get("model"):
            raise RuntimeError(f"No model configured for task '{task}' in llm_config.yml")
        return cfg

    def _fallback_model(self, cfg: dict[str, Any]) -> str | None:
        raw = (cfg.get("fallback_model") or "").strip()
        return raw or None

    def _can_call_model(self, model: str, *, for_fallback: bool = False) -> bool:
        """True if we have credentials for this LiteLLM model id."""
        m = (model or "").strip().lower()
        if m.startswith("gemini/"):
            return bool(
                getattr(self.settings, "gemini_api_key", "")
                or os.environ.get("GEMINI_API_KEY")
                or os.environ.get("GOOGLE_API_KEY")
            )
        if m.startswith("openrouter/"):
            return bool(
                getattr(self.settings, "openrouter_api_key", "")
                or os.environ.get("OPENROUTER_API_KEY")
            )
        if m.startswith("groq/"):
            if for_fallback:
                fb = list(getattr(self.settings, "groq_api_keys_fallback", []) or [])
                if fb:
                    return True
            keys = list(getattr(self.settings, "groq_api_keys", []) or [])
            return bool(
                keys
                or getattr(self.settings, "groq_api_key", "")
                or os.environ.get("GROQ_API_KEY")
            )
        if m.startswith("openai/"):
            return bool(getattr(self.settings, "openai_api_key", "") or os.environ.get("OPENAI_API_KEY"))
        if m.startswith("anthropic/"):
            return bool(
                getattr(self.settings, "anthropic_api_key", "") or os.environ.get("ANTHROPIC_API_KEY")
            )
        return True

    @staticmethod
    def _is_provider_rate_limit(exc: BaseException) -> bool:
        text = str(exc).lower()
        if "rate_limit" in text or "rate limit" in text or "ratelimit" in text:
            return True
        name = type(exc).__name__.lower()
        return "ratelimit" in name

    @staticmethod
    def _is_openrouter_model(model: str) -> bool:
        return (model or "").strip().lower().startswith("openrouter/")

    @staticmethod
    def _wants_prompt_cache(model: str, cfg: dict[str, Any]) -> bool:
        """Whether to attach explicit cache_control / Gemini cachedContents markers.

        - gemini/*: opt-in via prompt_cache (paid CachedContent storage).
        - openrouter/*: default ON (Anthropic/Gemini breakpoints + sticky session).
          Set prompt_cache: false to disable. OpenAI/DeepSeek still benefit from
          OpenRouter automatic caching + session_id even when markers are off.
        """
        m = (model or "").strip().lower()
        if m.startswith("openrouter/"):
            if "prompt_cache" in cfg:
                return bool(cfg.get("prompt_cache"))
            return True
        if not bool(cfg.get("prompt_cache")):
            return False
        return m.startswith("gemini/")

    @staticmethod
    def _openrouter_upstream(model: str) -> str:
        """Strip openrouter/ prefix → upstream id (e.g. openai/gpt-oss-120b)."""
        m = (model or "").strip()
        low = m.lower()
        if low.startswith("openrouter/"):
            return m.split("/", 1)[1]
        return m

    @classmethod
    def _is_openrouter_anthropic(cls, model: str) -> bool:
        up = cls._openrouter_upstream(model).lower()
        return up.startswith("anthropic/") or "/claude" in up

    @classmethod
    def _cache_control_for_model(cls, model: str, prompt_cache_ttl: str) -> dict[str, Any]:
        """Build a cache_control object for content-block breakpoints.

        Anthropic (via OpenRouter) accepts ttl ``1h``. Qwen/Alibaba and most
        OpenAI-compatible routes only honour ``{"type": "ephemeral"}`` — a ``1h``
        ttl can cause some endpoints to ignore the breakpoint entirely.
        """
        cc: dict[str, Any] = {"type": "ephemeral"}
        raw = (prompt_cache_ttl or "").strip()
        m = (model or "").strip().lower()
        if m.startswith("openrouter/"):
            if not cls._is_openrouter_anthropic(model):
                return cc  # no ttl for Qwen / gpt-oss / Gemini-on-OR
            if raw in {"1h", "3600s", "3600", "1hr", "60m"}:
                cc["ttl"] = "1h"
            elif raw and raw not in {"5m", "300s", "300"}:
                cc["ttl"] = raw
            return cc
        if raw:
            cc["ttl"] = raw
        return cc

    # Cheap-first gpt-oss hosts that still honour prompt cache (Near AI / DeepInfra
    # beat Crusoe on $; Crusoe caches well but cache_read ≈ full input price).
    # AkashML ignored: sticky landed there with ~0 real cache hits in probes.
    _OPENROUTER_CACHE_PROVIDER_ORDER = (
        "Near AI",
        "DeepInfra",
        "Venice",
        "CoreWeave",
        "DigitalOcean",
        "Crusoe",
        "Parasail",
        "BaseTen",
        "Nebius",
    )
    _OPENROUTER_CACHE_PROVIDER_IGNORE = (
        "AkashML",
        "Google",
        "SambaNova",
        "Amazon Bedrock",
        "Together",
        "Cerebras",
        "Groq",
    )

    def _openrouter_provider_prefs(self, model: str, cfg: dict[str, Any] | None = None) -> dict[str, Any]:
        """Prefer OpenRouter endpoints that actually honour prompt cache reads."""
        cfg = cfg or {}
        raw = cfg.get("openrouter_provider")
        if isinstance(raw, dict) and raw:
            return dict(raw)
        global_or = ((self._llm_config or {}).get("openrouter") or {})
        raw_global = global_or.get("provider")
        if isinstance(raw_global, dict) and raw_global:
            return dict(raw_global)
        # Default: bias toward cache-capable hosts. allow_fallbacks keeps throughput
        # if the preferred set is saturated.
        return {
            "order": list(self._OPENROUTER_CACHE_PROVIDER_ORDER),
            "ignore": list(self._OPENROUTER_CACHE_PROVIDER_IGNORE),
            "allow_fallbacks": True,
        }

    @staticmethod
    def _is_cache_storage_exhausted(exc: BaseException) -> bool:
        text = str(exc)
        return (
            "CachedContentStorage" in text
            or "TotalCachedContentStorage" in text
            or ("cachedContent" in text and "RESOURCE_EXHAUSTED" in text)
        )

    def _openrouter_api_key(self) -> str | None:
        key = (
            getattr(self.settings, "openrouter_api_key", "")
            or os.environ.get("OPENROUTER_API_KEY")
            or ""
        ).strip()
        return key or None

    def _openrouter_extra_headers(self) -> dict[str, str]:
        headers: dict[str, str] = {}
        referer = (
            getattr(self.settings, "openrouter_http_referer", "")
            or os.environ.get("OPENROUTER_HTTP_REFERER")
            or ""
        ).strip()
        title = (
            getattr(self.settings, "openrouter_app_title", "")
            or os.environ.get("OPENROUTER_APP_TITLE")
            or ""
        ).strip()
        if referer:
            headers["HTTP-Referer"] = referer
        if title:
            headers["X-Title"] = title
        return headers

    def _litellm_completion(
        self,
        *,
        model: str,
        system: str,
        user: str,
        temperature: float,
        api_key: str | None = None,
        prompt_cache: bool = False,
        prompt_cache_ttl: str = "3600s",
        task: str | None = None,
        task_cfg: dict[str, Any] | None = None,
    ) -> tuple[str, str]:
        litellm = ensure_litellm()
        is_openrouter = self._is_openrouter_model(model)
        cache_ctrl = (
            self._cache_control_for_model(model, prompt_cache_ttl) if prompt_cache else None
        )

        if prompt_cache and cache_ctrl is not None:
            # Content-block breakpoint (Anthropic / Qwen explicit / Gemini-on-OR).
            # This is what actually drives cache hits for gpt-oss on Crusoe etc.
            system_content: Any = [
                {
                    "type": "text",
                    "text": system,
                    "cache_control": cache_ctrl,
                }
            ]
        else:
            system_content = system

        complete_kwargs: dict[str, Any] = {
            "model": model,
            "messages": [
                {"role": "system", "content": system_content},
                {"role": "user", "content": user},
            ],
            # Per-call as well as ensure_litellm(): unsupported provider params are ignored.
            "drop_params": True,
        }
        # Gemini 3.x Flash rejects `temperature` entirely (UnsupportedParamsError).
        # Older Gemini / Groq / OpenAI / OpenRouter still accept it.
        if not (model or "").strip().lower().startswith("gemini/"):
            complete_kwargs["temperature"] = temperature
        if api_key:
            complete_kwargs["api_key"] = api_key
        elif is_openrouter:
            or_key = self._openrouter_api_key()
            if or_key:
                complete_kwargs["api_key"] = or_key

        if is_openrouter:
            headers = self._openrouter_extra_headers()
            if headers:
                complete_kwargs["extra_headers"] = headers
            # session_id groups requests; provider.order biases onto cache-capable hosts.
            # (Bare sticky without order was pinning us to AkashML with ~0 cache hits.)
            session = f"wct-{(task or 'llm').strip() or 'llm'}"
            extra_body: dict[str, Any] = {
                "session_id": session,
                "prompt_cache_key": session,
                "provider": self._openrouter_provider_prefs(model, task_cfg),
            }
            # Top-level cache_control is Anthropic automatic-caching only.
            if prompt_cache and self._is_openrouter_anthropic(model) and cache_ctrl is not None:
                extra_body["cache_control"] = cache_ctrl
            complete_kwargs["extra_body"] = extra_body

        try:
            response = litellm.completion(**complete_kwargs)
        except Exception as exc:
            # Free/new Gemini projects often have cache storage quota 0 — retry without cache.
            if prompt_cache and self._is_cache_storage_exhausted(exc):
                logger.warning(
                    "prompt_cache unavailable (%s); retrying without explicit cache",
                    str(exc)[:160],
                )
                return self._litellm_completion(
                    model=model,
                    system=system,
                    user=user,
                    temperature=temperature,
                    api_key=api_key,
                    prompt_cache=False,
                    task=task,
                    task_cfg=task_cfg,
                )
            raise
        self._log_openrouter_cache_usage(model=model, task=task, response=response)
        content = response.choices[0].message.content or ""
        return content, model

    @staticmethod
    def _log_openrouter_cache_usage(*, model: str, task: str | None, response: Any) -> None:
        if not (model or "").lower().startswith("openrouter/"):
            return
        try:
            usage = getattr(response, "usage", None)
            if usage is None and isinstance(response, dict):
                usage = response.get("usage")
            if usage is None:
                return
            if hasattr(usage, "model_dump"):
                usage = usage.model_dump()
            elif not isinstance(usage, dict):
                usage = getattr(usage, "__dict__", {}) or {}
            details = (
                usage.get("prompt_tokens_details")
                or usage.get("input_tokens_details")
                or {}
            )
            if hasattr(details, "model_dump"):
                details = details.model_dump()
            elif not isinstance(details, dict):
                details = {}
            prompt = usage.get("prompt_tokens") or usage.get("input_tokens")
            cached = details.get("cached_tokens")
            written = details.get("cache_write_tokens")
            if cached is None and written is None:
                return
            logger.info(
                "openrouter_cache task=%s model=%s prompt_tokens=%s cached_tokens=%s cache_write_tokens=%s",
                task or "?",
                model,
                prompt,
                cached,
                written,
            )
        except Exception:
            logger.debug("openrouter_cache usage parse failed", exc_info=True)

    # Tasks that must not share rate-limit buckets with email classify/extract.
    _INTERACTIVE_GROQ_TASKS = frozenset({"parse_enrichment", "extract_commitments"})

    def _groq_keys_for_task(self, task: str, cfg: dict[str, Any]) -> list[str]:
        """Interactive enrichment/UI vs email-ingest Groq key pools."""
        pool = str(cfg.get("groq_pool") or "").strip().lower()
        if not pool:
            pool = "interactive" if task in self._INTERACTIVE_GROQ_TASKS else "ingest"
        if pool in {"interactive", "enrichment", "ui"}:
            keys = list(getattr(self.settings, "groq_api_keys_interactive", []) or [])
            if keys:
                return keys
        return list(getattr(self.settings, "groq_api_keys", []) or [])

    def _complete_with_fallback(
        self,
        *,
        task: str,
        primary: str,
        fallback: str,
        system: str,
        user: str,
        temperature: float,
        cache_ttl: str,
        cfg: dict[str, Any],
        reason: str,
    ) -> tuple[str, str]:
        """Run fallback_model; Groq fallbacks use GROQ_API_KEY_FALLBACK only."""
        from app.ai.groq_rate_limit import is_groq_model, maybe_wait_for_groq

        logger.info(
            "llm overflow task=%s primary=%s → fallback=%s (%s)",
            task,
            primary,
            fallback,
            reason,
        )
        api_key = None
        if is_groq_model(fallback):
            fb_keys = list(getattr(self.settings, "groq_api_keys_fallback", []) or [])
            if not fb_keys:
                raise RuntimeError(
                    "GROQ_API_KEY_FALLBACK is required when fallback_model is groq/*"
                )
            api_key = maybe_wait_for_groq(
                enabled=bool(self.settings.groq_free),
                redis_url=self.settings.redis_url,
                model=fallback,
                system=system,
                user=user,
                llm_config=self._llm_config,
                api_keys=fb_keys,
                max_wait_seconds=None,
            )
        return self._litellm_completion(
            model=fallback,
            system=system,
            user=user,
            temperature=temperature,
            api_key=api_key,
            prompt_cache=self._wants_prompt_cache(fallback, cfg),
            prompt_cache_ttl=cache_ttl,
            task=task,
            task_cfg=cfg,
        )

    def _complete(self, task: str, system: str, user: str) -> tuple[str, str]:
        from app.ai.groq_rate_limit import RateLimitWaitError, is_groq_model, maybe_wait_for_groq

        cfg = self._task_cfg(task)
        model = str(cfg["model"])
        temperature = float(cfg.get("temperature", 0))
        fallback = self._fallback_model(cfg)
        fallback_on = str(cfg.get("fallback_on") or "groq_rate_limit").strip().lower()
        try:
            wait_cap = float(cfg.get("fallback_wait_seconds", 3))
        except (TypeError, ValueError):
            wait_cap = 3.0
        cache_ttl = str(cfg.get("prompt_cache_ttl") or "3600s")
        # When overflow is configured, only briefly wait for Groq before switching.
        use_overflow = (
            bool(fallback)
            and fallback_on in {"groq_rate_limit", "rate_limit", "any"}
            and self._can_call_model(fallback, for_fallback=True)
        )
        fallback_temperature = temperature
        if use_overflow and cfg.get("fallback_temperature") is not None:
            try:
                fallback_temperature = float(cfg["fallback_temperature"])
            except (TypeError, ValueError):
                fallback_temperature = temperature
        elif use_overflow and "gemini-3" in (fallback or "").lower():
            # Gemini 3+ with temperature 0 can hang; default overflow to 1.0.
            fallback_temperature = 1.0

        _export_api_keys_to_environ(self.settings)
        groq_keys = self._groq_keys_for_task(task, cfg)

        groq_key = None
        try:
            groq_key = maybe_wait_for_groq(
                enabled=bool(self.settings.groq_free),
                redis_url=self.settings.redis_url,
                model=model,
                system=system,
                user=user,
                llm_config=self._llm_config,
                api_keys=groq_keys,
                max_wait_seconds=wait_cap if use_overflow and is_groq_model(model) else None,
            )
        except RateLimitWaitError as exc:
            if use_overflow:
                return self._complete_with_fallback(
                    task=task,
                    primary=model,
                    fallback=fallback,  # type: ignore[arg-type]
                    system=system,
                    user=user,
                    temperature=fallback_temperature,
                    cache_ttl=cache_ttl,
                    cfg=cfg,
                    reason=str(exc),
                )
            # No fallback — Celery retries after TransientLLMError.
            raise RuntimeError(f"rate_limit: {exc}") from exc

        try:
            return self._litellm_completion(
                model=model,
                system=system,
                user=user,
                temperature=temperature,
                api_key=groq_key,
                prompt_cache=self._wants_prompt_cache(model, cfg),
                prompt_cache_ttl=cache_ttl,
                task=task,
                task_cfg=cfg,
            )
        except Exception as exc:
            if use_overflow and self._is_provider_rate_limit(exc):
                return self._complete_with_fallback(
                    task=task,
                    primary=model,
                    fallback=fallback,  # type: ignore[arg-type]
                    system=system,
                    user=user,
                    temperature=fallback_temperature,
                    cache_ttl=cache_ttl,
                    cfg=cfg,
                    reason="provider 429",
                )
            raise

    def _classify_provider(self) -> str:
        cfg = self._task_cfg("classify")
        return str(cfg.get("provider") or "litellm").strip().lower()

    def classify(self, email: EmailContext) -> ClassificationResult:
        """Chat-model classify by default. provider=jev opts in after a shadow pass.

        shadow_jev runs Jev beside the chat model and logs the diff. The returned
        result — and therefore the confidence gate — stays the chat model.
        """
        if self._classify_provider() == "jev":
            return self._classify_jev(email)
        result = self._classify_litellm(email)
        if bool(self._task_cfg("classify").get("shadow_jev")):
            self._shadow_jev(email, result)
        return result

    def _classify_litellm(self, email: EmailContext) -> ClassificationResult:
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

    def _classify_jev(self, email: EmailContext) -> ClassificationResult:
        from app.ai.jev import JevClient, jev_settings_from_config

        cfg = jev_settings_from_config(self._llm_config)
        client = JevClient(
            api_key=getattr(self.settings, "jev_api_key", "") or "",
            endpoint=cfg["endpoint"],
            model=cfg["model"],
            noul_threshold=cfg["noul_threshold"],
            max_body_chars=cfg["max_body_chars"],
        )
        return client.classify(email)

    def _shadow_jev(self, email: EmailContext, primary: ClassificationResult) -> None:
        """Log Jev vs chat category. Never replaces primary (gate stays put)."""
        try:
            shadow = self._classify_jev(email)
        except Exception as exc:
            logger.warning("jev shadow failed for %s: %s", email.raw_email_id, exc)
            return
        agree = shadow.primary_category == primary.primary_category
        logger.info(
            "jev_shadow raw_email=%s chat=%s jev=%s agree=%s jev_confidence=%.3f gate=chat",
            email.raw_email_id,
            primary.primary_category,
            shadow.primary_category,
            agree,
            shadow.confidence,
        )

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
        """Suggest commitments. The caller confirms before any row is written."""
        system = load_prompt("commitments.txt")
        user = json.dumps(thread.model_dump(mode="json"), default=str)
        content, model = self._complete("extract_commitments", system, user)
        data = parse_json_payload(content)
        return commitments_from_payload(data, model)


def commitments_from_payload(data: Any, model_ref: str | None) -> list[Commitment]:
    """Accept {commitments: [...]} or a bare list. Drop rows that are not concrete promises."""
    raw = data.get("commitments") if isinstance(data, dict) else data
    if not isinstance(raw, list):
        return []
    out: list[Commitment] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        try:
            row = Commitment.model_validate(item)
        except ValidationError:
            continue
        if not row.text.strip():
            continue
        row.model_ref = model_ref
        out.append(row)
    return out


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
        "OPENROUTER_API_KEY": getattr(settings, "openrouter_api_key", "") or "",
        "GROQ_API_KEY": settings.groq_api_key or (
            settings.groq_api_keys[0] if getattr(settings, "groq_api_keys", None) else ""
        ),
    }
    for env_name, value in mapping.items():
        if value and not os.environ.get(env_name):
            os.environ[env_name] = value


def _has_api_keys(settings: Settings) -> bool:
    return bool(
        settings.openai_api_key
        or settings.anthropic_api_key
        or settings.gemini_api_key
        or getattr(settings, "openrouter_api_key", "")
        or settings.groq_api_key
        or getattr(settings, "groq_api_key1", "")
        or getattr(settings, "groq_api_key2", "")
        or getattr(settings, "groq_api_key_fallback", "")
        or getattr(settings, "groq_api_key_enrichment", "")
        or bool(getattr(settings, "groq_api_keys", None))
        or os.environ.get("OPENAI_API_KEY")
        or os.environ.get("ANTHROPIC_API_KEY")
        or os.environ.get("GEMINI_API_KEY")
        or os.environ.get("GOOGLE_API_KEY")
        or os.environ.get("OPENROUTER_API_KEY")
        or os.environ.get("GROQ_API_KEY")
        or os.environ.get("GROQ_API_KEY1")
        or os.environ.get("GROQ_API_KEY2")
        or os.environ.get("GROQ_API_KEY3")
        or os.environ.get("GROQ_API_KEY_ENRICHMENT")
        or os.environ.get("GROQ_API_KEY_FALLBACK")
        or os.environ.get("GROA_API_KEY_FALLBACK")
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
    "ensure_litellm",
    "get_ai_service",
    "load_prompt",
    "parse_json_payload",
]
