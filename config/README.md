# Google Workspace / Gmail (service account for domain-wide delegation)
#
# Place the real key at: config/credentials.json
# (copy from Google Cloud → IAM → Service Accounts → Keys)
#
# Required Workspace admin setup (once):
# 1. Enable Gmail API (and Drive API if using scripts/download_google_drive.py) on the GCP project.
# 2. Note the service account client_id from the JSON.
# 3. In Admin Console → Security → API controls → Domain-wide delegation,
#    authorize that client_id with scope(s):
#    https://www.googleapis.com/auth/gmail.readonly
#    https://www.googleapis.com/auth/drive.readonly   # optional; Drive export script only
# 4. Configure which user mailboxes WCT may impersonate (GMAIL_MAILBOXES in .env / Masters).
# 5. First-run history lookback: GMAIL_BOOTSTRAP_QUERY (default newer_than:365d).
#    After mailbox_sync_state has a historyId, only incremental sync runs.#
# MVP: read-only. Do not request gmail.send until Phase 5.
#
# Offline Drive dump for one mailbox (after drive.readonly is delegated):
#   uv run --project backend python scripts/download_google_drive.py user@vpstechnics.in
#   uv run --project backend python scripts/download_google_drive.py user@vpstechnics.in --include-shared --out ./drive_exports
#
# Cross-mailbox de-dupe uses RFC Message-ID (see docs/05 §7, docs/06 §2), not Gmail ids.
#
# LLM routing (no secrets): config/llm_config.yml — task → LiteLLM model id.
# Default path: openrouter/... (OPENROUTER_API_KEY) — cheaper than Groq free-tier
# after Groq TPM cuts; prompt caching on by default (cache_control + provider order
# favoring Crusoe/DeepInfra/…; AkashML ignored — sticky-only pinned there with ~0 hits).
# Optional OPENROUTER_HTTP_REFERER / OPENROUTER_APP_TITLE for OpenRouter attribution.
# Other providers if you switch back: groq/... (GROQ_API_KEY + KEY1/2/3; GROQ_FREE +
# groq_rate_limits), gemini/..., anthropic/..., openai/...
# GROQ_API_KEY_ENRICHMENT / GROQ_API_KEY_FALLBACK only matter when tasks use groq/*.
# Gemini explicit prompt_cache: true only with CachedContent storage quota.
# Recreate worker/backend after changing keys or llm_config.yml.
# Jev (classification only): JEV_API_KEY. Gate stays on the chat model until
# scripts/shadow_jev_classify.py reports flip_gate=True.
# Never commit credentials.json.

GOOGLE_APPLICATION_CREDENTIALS=config/credentials.json
# Optional explicit alias used by the app:
# GMAIL_CREDENTIALS_PATH=config/credentials.json
# LLM_CONFIG_PATH=config/llm_config.yml
