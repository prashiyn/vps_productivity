"""Category → summary-family prompt composition (docs/09)."""

from __future__ import annotations

import logging
from pathlib import Path

from app.schemas.ai_contracts import CLASSIFICATION_CATEGORIES

logger = logging.getLogger(__name__)

PROMPTS_DIR = Path(__file__).resolve().parent / "prompts"

# Family id → prompt filename on disk (authoritative; do not use typo duplicates).
FAMILY_PROMPT_FILES: dict[str, str] = {
    "commercial_business": "commercial_business.txt",
    "service_complaints": "service_and_complaints.txt",
    "engineering_project": "engineering_project.txt",
    "meeting_events": "meeting_events.txt",
    "supplier_procurement": "supplier_procurement.txt",
    "finance_accounts": "finance_accounts.txt",
    "purchase_order": "purchase_order.txt",
    "information_internal": "information_internal.txt",
    "personal_irrelevant_unknown": "personal_irrelevant_unknown.txt",
}

# Every classifier category must map. No silent default.
SUMMARY_FAMILY_MAP: dict[str, str] = {
    "RFQ": "commercial_business",
    "INQUIRY": "commercial_business",
    "COMMERCIAL": "commercial_business",
    "CUSTOMER_COMMUNICATION": "commercial_business",
    "SERVICE_REQUEST": "service_complaints",
    "COMPLAINT": "service_complaints",
    "ENGINEERING": "engineering_project",
    "PROJECT": "engineering_project",
    "MEETING": "meeting_events",
    "EVENT": "meeting_events",
    "EXHIBITION": "meeting_events",
    "SUPPLIER_QUOTATION": "supplier_procurement",
    "SUPPLIER_COMMUNICATION": "supplier_procurement",
    "PURCHASE": "supplier_procurement",
    "PURCHASE_ORDER": "purchase_order",
    "INVOICE": "finance_accounts",
    "FINANCE_ACCOUNTS": "finance_accounts",
    "INFORMATION": "information_internal",
    "PUBLICATIONS": "information_internal",
    "INTERNAL": "information_internal",
    "PERSONAL": "personal_irrelevant_unknown",
    "IRRELEVANT": "personal_irrelevant_unknown",
    "IGNORE": "personal_irrelevant_unknown",
    "DUBIOUS": "information_internal",
    "UNKNOWN": "personal_irrelevant_unknown",
}


def _assert_complete_mapping() -> None:
    missing = [c for c in CLASSIFICATION_CATEGORIES if c not in SUMMARY_FAMILY_MAP]
    if missing:
        raise RuntimeError(f"SUMMARY_FAMILY_MAP missing categories: {missing}")


_assert_complete_mapping()


def resolve_summary_family(category: str | None) -> str:
    """Return family id for category. Invalid category fails loudly (except blank → UNKNOWN)."""
    cat = (category or "UNKNOWN").strip().upper().replace(" ", "_")
    if cat not in SUMMARY_FAMILY_MAP:
        raise ValueError(f"No summary family for category: {category!r}")
    return SUMMARY_FAMILY_MAP[cat]


def _read_prompt(name: str) -> str:
    path = PROMPTS_DIR / name
    if not path.is_file():
        raise FileNotFoundError(f"Summary prompt not found: {path}")
    return path.read_text(encoding="utf-8").strip()


def _production_json_contract() -> str:
    """Use OUTPUT FORMAT onward from production_structure_summarizer to avoid role duplication."""
    full = _read_prompt("production_structure_summarizer.txt")
    marker = "OUTPUT FORMAT"
    idx = full.find(marker)
    if idx >= 0:
        return full[idx:].strip()
    return full


def get_summary_prompt(category: str | None) -> tuple[str, str]:
    """Compose base + family + JSON contract. Returns (system_prompt, family_id)."""
    family = resolve_summary_family(category)
    filename = FAMILY_PROMPT_FILES[family]
    base = _read_prompt("summarizer_base_prompt.txt")
    family_body = _read_prompt(filename)
    contract = _production_json_contract()
    system = (
        f"{base}\n\n"
        f"==================================================\n"
        f"SUMMARY FAMILY: {family}\n"
        f"==================================================\n\n"
        f"{family_body}\n\n"
        f"==================================================\n"
        f"PRODUCTION OUTPUT CONTRACT\n"
        f"==================================================\n\n"
        f"{contract}\n\n"
        f"summary_family for this request: {family}\n"
        f"primary_category for this request: {(category or 'UNKNOWN').strip().upper()}\n"
    )
    return system, family


def build_summarizer_user_payload(thread) -> str:
    """Assemble structured user payload with latest message clearly marked (docs/09)."""
    import json

    messages = list(thread.messages or [])
    if not messages and thread.email_snippets:
        messages = [{"body": s} for s in thread.email_snippets]

    lines: list[str] = []
    lines.append("CLASSIFICATION")
    lines.append(json.dumps(thread.classification or {}, default=str))
    lines.append("")
    lines.append("EXTRACTION")
    lines.append(json.dumps(thread.extraction or {}, default=str))
    lines.append("")
    lines.append("BUSINESS OBJECT")
    lines.append(
        json.dumps(
            {
                "object_code": thread.object_code,
                "title": thread.title,
                "object_type": thread.object_type,
                "status": thread.status,
                "primary_category": thread.primary_category,
                **(thread.object_fields or {}),
            },
            default=str,
        )
    )
    lines.append("")
    lines.append("THREAD MESSAGES")
    if not messages:
        lines.append("(none)")
    else:
        for i, msg in enumerate(messages):
            label = "LATEST MESSAGE" if i == len(messages) - 1 else f"Message {i + 1}"
            lines.append(f"[{label}]")
            if isinstance(msg, dict):
                for key in ("date", "from", "from_email", "subject", "body"):
                    if msg.get(key):
                        lines.append(f"{key}: {msg[key]}")
                # fallback dump extras
                extras = {
                    k: v
                    for k, v in msg.items()
                    if k not in {"date", "from", "from_email", "subject", "body"} and v
                }
                if extras:
                    lines.append(json.dumps(extras, default=str))
            else:
                lines.append(str(msg))
            lines.append("")
    if thread.recent_activities:
        lines.append("RECENT ACTIVITIES")
        lines.append(json.dumps(thread.recent_activities, default=str))
    return "\n".join(lines)
