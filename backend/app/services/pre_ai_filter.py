"""Cheap pre-AI filters — drop personal/newsletter/spam before LLM spend."""

from __future__ import annotations

from dataclasses import dataclass

from app.core.config import Settings, get_settings
from app.services.email_identity import extract_address


@dataclass(frozen=True)
class FilterDecision:
    ignore: bool
    reason: str | None = None


def should_ignore_email(
    *,
    from_email: str | None,
    label_ids: list[str] | None = None,
    settings: Settings | None = None,
) -> FilterDecision:
    """
    Return ignore=True when sender domain, sender, or Gmail label matches deny lists.
    """
    cfg = settings or get_settings()
    labels = {lab.lower() for lab in (label_ids or [])}

    for lab in labels:
        if lab in cfg.deny_labels:
            return FilterDecision(True, f"deny_label:{lab}")

    addr = extract_address(from_email) or (from_email or "").strip().lower()
    if addr and addr in cfg.deny_senders:
        return FilterDecision(True, f"deny_sender:{addr}")

    if addr and "@" in addr:
        domain = addr.rsplit("@", 1)[-1]
        if domain in cfg.deny_domains:
            return FilterDecision(True, f"deny_domain:{domain}")

    return FilterDecision(False, None)
