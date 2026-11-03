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
    groq_api_key: str = ""
    # Second free-tier Groq key (parallel quota). Optional more via future GROQ_API_KEY2…
    groq_api_key1: str = ""
    jev_api_key: str = ""
    # When true, enforce per-model Groq free-tier limits from llm_config.yml
    # (Redis sliding window on RPM/RPD/TPM/TPD before each groq/* completion).
    groq_free: bool = False

    @property
    def groq_api_keys(self) -> list[str]:
        """All configured Groq keys (primary + GROQ_API_KEY1), deduped."""
        from app.ai.groq_rate_limit import collect_groq_keys

        return collect_groq_keys(self.groq_api_key, self.groq_api_key1)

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
