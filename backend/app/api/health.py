from fastapi import APIRouter

from app.core.config import get_settings

router = APIRouter(tags=["health"])


@router.get("/health")
def health():
    settings = get_settings()
    llm = settings.load_llm_config()
    return {
        "status": "ok",
        "app": settings.app_name,
        "env": settings.app_env,
        "llm_tasks_configured": list((llm.get("tasks") or {}).keys()),
    }
