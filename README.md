# VPS Work Control Tower (WCT)

System of record for commitments and work — Email Control Tower MVP.
See `/docs` for product specs. Build order: `/docs/07_CURSOR_BUILD_PLAN.md`.

## Quick start

```bash
cp .env.example .env
# Place Google service-account key at config/credentials.json
docker compose up --build
```

Host ports (non-standard to avoid clashes):

| Service | URL / port |
|---------|------------|
| UI | http://localhost:3010 |
| API | http://localhost:8010 (`/health`, `/docs`) |
| Postgres | `localhost:5436` |
| Redis | `localhost:6383` |
| MinIO API | http://localhost:9003 |
| MinIO console | http://localhost:9004 |

Gmail first-run lookback: `GMAIL_BOOTSTRAP_QUERY=newer_than:365d` in `.env` (then incremental via `historyId`).

## Stack

Next.js · FastAPI · PostgreSQL 16 · Redis/Celery · MinIO · Google OAuth · Gmail DWD · LiteLLM
