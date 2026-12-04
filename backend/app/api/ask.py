"""Ask VPS stub — structured preset queries only (Phase 4 full copilot)."""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.security import CurrentUser, get_current_user

router = APIRouter(prefix="/api/ask", tags=["ask"])

PRESETS = {
    "overdue_rfqs": {"preset": "overdue", "object_type": "rfq"},
    "unowned": {"preset": "unowned"},
    "waiting_on_customer": {"preset": "waiting_external"},
}


@router.get("/presets")
def list_presets(user: CurrentUser = Depends(get_current_user)):
    return {"presets": list(PRESETS.keys()), "note": "MVP stub — maps to Work List filters"}


@router.post("")
def ask(
    body: dict,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    q = (body.get("query") or "").lower()
    for key, mapping in PRESETS.items():
        if key.replace("_", " ") in q or key in q:
            return {"matched": key, "work_list": mapping, "answer": f"Open Work List preset: {mapping}"}
    return {
        "matched": None,
        "answer": "Try: overdue RFQs, unowned, waiting on customer. Full Ask VPS is Phase 4.",
    }
