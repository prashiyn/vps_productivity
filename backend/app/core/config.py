from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "vps-wct"
    app_env: str = "local"
    secret_key: str = "dev-secret"
    backend_cors_origins: str = "http://localhost:3000"

    database_url: str = "postgresql+psycopg://wct:wct@localhost:5432/wct"

    redis_url: str = "redis://localhost:6379/0"
    celery_broker_url: str = "redis://localhost:6379/0"
    celery_result_backend: str = "redis://localhost:6379/1"

    s3_endpoint_url: str = "http://localhost:9000"
    s3_access_key: str = "minioadmin"
    s3_secret_key: str = "minioadmin"
    s3_bucket: str = "wct-attachments"

    google_client_id: str = ""
    google_client_secret: str = ""
    google_allowed_domain: str = "example.com"
    google_redirect_uri: str = "http://localhost:8000/api/auth/callback"
    # Browser URL of the UI after OAuth (use localhost for Google).
    frontend_public_url: str = ""

    gmail_credentials_path: str = "config/credentials.json"
    gmail_mailboxes: str = ""
    gmail_poll_interval_seconds: int = 120
    # First-run (no historyId) Gmail search query. After bootstrap, sync is incremental.
    gmail_bootstrap_query: str = "newer_than:365d"

    # RFQ: days after quotation_sent_at with no external reply → follow-up tag
    quotation_follow_up_silence_days: int = 3

    # Daily digest + critical backstop (UTC). Crontab hour/minute for Celery beat.
    digest_hour_utc: int = 2
    digest_minute_utc: int = 0

    # Pre-AI filters (comma-separated). Applied before enqueueing classify/extract.
    pre_ai_deny_domains: str = ""
    pre_ai_deny_senders: str = ""
    pre_ai_deny_labels: str = "CATEGORY_PROMOTIONS,CATEGORY_SOCIAL,CATEGORY_FORUMS,SPAM"

    llm_config_path: str = "config/llm_config.yml"
    anthropic_api_key: str = ""
    openai_api_key: str = ""
    gemini_api_key: str = ""
    # OpenRouter (LiteLLM openrouter/... models). Key from https://openrouter.ai/keys
    openrouter_api_key: str = ""
    # Optional attribution headers (OpenRouter leaderboard / app identity).
    openrouter_http_referer: str = "https://vps-wct.local"
    openrouter_app_title: str = "VPS Work Control Tower"
    groq_api_key: str = ""
    # Extra free-tier Groq keys for email ingest (classify/extract/summarize).
    # Multiplexed with GROQ_API_KEY via Redis rate-limit buckets (~N× throughput).
    groq_api_key1: str = ""
    groq_api_key2: str = ""
    groq_api_key3: str = ""
    # Dedicated Groq key for enrichment / interactive UI (not shared with email ingest).
    groq_api_key_enrichment: str = ""
    # Dedicated Groq key for overflow when fallback_model is also groq/* (not shared
    # with ingest/enrichment pools). Prefer GROQ_API_KEY_FALLBACK; GROA_* is a typo alias.
    groq_api_key_fallback: str = ""
    jev_api_key: str = ""
    # When true, enforce per-model Groq free-tier limits from llm_config.yml
    # (Redis sliding window on RPM/RPD/TPM/TPD before each groq/* completion).
    groq_free: bool = False

    def _reserved_groq_keys(self) -> set[str]:
        """Keys that must not share the ingest pool (enrichment + fallback)."""
        import os

        reserved: set[str] = set()
        for raw in (
            self.groq_api_key_enrichment,
            self.groq_api_key_fallback,
            os.environ.get("GROQ_API_KEY_FALLBACK"),
            os.environ.get("GROA_API_KEY_FALLBACK"),
        ):
            k = (raw or "").strip()
            if k:
                reserved.add(k)
        return reserved

    def _numbered_groq_key_values(self) -> list[str]:
        """GROQ_API_KEY1, KEY2, KEY3… from settings fields + env, sorted by number."""
        import os
        import re

        by_n: dict[int, str] = {}
        for n, value in (
            (1, self.groq_api_key1),
            (2, self.groq_api_key2),
            (3, self.groq_api_key3),
        ):
            raw = (value or "").strip()
            if raw:
                by_n[n] = raw
        for name, value in os.environ.items():
            m = re.fullmatch(r"GROQ_API_KEY(\d+)", name)
            if not m:
                continue
            raw = (value or "").strip()
            if raw:
                by_n[int(m.group(1))] = raw
        return [by_n[n] for n in sorted(by_n)]

    @property
    def groq_api_keys(self) -> list[str]:
        """Ingest pool: GROQ_API_KEY + KEY1 + KEY2 + KEY3… (excludes enrichment/fallback)."""
        from app.ai.groq_rate_limit import collect_groq_keys

        keys = collect_groq_keys(self.groq_api_key, *self._numbered_groq_key_values())
        reserved = self._reserved_groq_keys()
        if reserved:
            keys = [k for k in keys if k not in reserved]
        return keys

    @property
    def groq_api_keys_interactive(self) -> list[str]:
        """Enrichment / UI pool — GROQ_API_KEY_ENRICHMENT only (falls back to ingest)."""
        from app.ai.groq_rate_limit import collect_groq_keys

        enrich = collect_groq_keys(self.groq_api_key_enrichment)
        return enrich or list(self.groq_api_keys)

    @property
    def groq_api_keys_fallback(self) -> list[str]:
        """Overflow pool when fallback_model is groq/* — GROQ_API_KEY_FALLBACK only."""
        import os

        from app.ai.groq_rate_limit import collect_groq_keys

        # Prefer canonical name; accept GROA_* typo if present in the environment.
        return collect_groq_keys(
            self.groq_api_key_fallback,
            os.environ.get("GROQ_API_KEY_FALLBACK"),
            os.environ.get("GROA_API_KEY_FALLBACK"),
        )

    ai_confidence_auto: float = 0.95
    ai_confidence_suggest: float = 0.80

    # Slice 11 acceptance harness (docs/02 §9)
    acceptance_window_days: int = 7
    acceptance_capture_target: float = 0.95
    acceptance_classification_target: float = 0.90

    # Near-duplicate soft create-gate + cross-mailbox thread bridge
    near_duplicate_window_minutes: int = 30
    near_duplicate_min_subject_len: int = 12

    # Publications → RAGFlow export (scripts/push_publications_ragflow.py).
    ragflow_base_url: str = "http://127.0.0.1:9380"
    ragflow_api_key: str = ""
    ragflow_dataset_name: str = "Publications"
    ollama_base_url: str = "http://127.0.0.1:11434"
    ollama_link_model: str = "qwen3:latest"

    @property
    def cors_origins(self) -> list[str]:
        return [o.strip() for o in self.backend_cors_origins.split(",") if o.strip()]

    @property
    def frontend_url(self) -> str:
        """Where Google OAuth sends the browser after login."""
        explicit = (self.frontend_public_url or "").strip().rstrip("/")
        if explicit:
            return explicit
        if self.cors_origins:
            return self.cors_origins[0].rstrip("/")
        return "http://localhost:3010"

    @property
    def mailbox_list(self) -> list[str]:
        return [m.strip() for m in self.gmail_mailboxes.split(",") if m.strip()]

    @staticmethod
    def _csv_set(value: str) -> set[str]:
        return {p.strip().lower() for p in value.split(",") if p.strip()}

    @property
    def deny_domains(self) -> set[str]:
        return self._csv_set(self.pre_ai_deny_domains)

    @property
    def deny_senders(self) -> set[str]:
        return self._csv_set(self.pre_ai_deny_senders)

    @property
    def deny_labels(self) -> set[str]:
        return self._csv_set(self.pre_ai_deny_labels)

    def load_llm_config(self) -> dict[str, Any]:
        path = Path(self.llm_config_path)
        if not path.is_file():
            # try repo-relative from /app
            alt = Path("/app") / self.llm_config_path
            path = alt if alt.is_file() else path
        if not path.is_file():
            return {"tasks": {}}
        with path.open() as f:
            return yaml.safe_load(f) or {"tasks": {}}


@lru_cache
def get_settings() -> Settings:
    return Settings()
