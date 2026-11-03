"""RFC Message-ID / thread-key helpers for cross-mailbox de-dupe."""

from __future__ import annotations

import hashlib
import re
from email.utils import getaddresses, parseaddr
from typing import Any

_MSG_ID_RE = re.compile(r"<[^>]+>|[^\s<>]+")


def normalize_message_id(value: str | None) -> str | None:
    """Strip angle brackets and whitespace; lowercase. None if empty."""
    if value is None:
        return None
    v = value.strip()
    if not v:
        return None
    if v.startswith("<") and v.endswith(">"):
        v = v[1:-1]
    v = v.strip().lower()
    return v or None


def parse_message_id_list(value: str | None) -> list[str]:
    """Parse References / In-Reply-To style lists into normalized ids (order preserved)."""
    if not value:
        return []
    out: list[str] = []
    seen: set[str] = set()
    for match in _MSG_ID_RE.findall(value):
        nid = normalize_message_id(match)
        if nid and nid not in seen:
            seen.add(nid)
            out.append(nid)
    return out


def fallback_hash(
    from_email: str | None,
    date: str | None,
    subject: str | None,
    body_prefix: str | None,
) -> str:
    """sha256(from|date|subject|body_prefix) when Message-ID is missing."""
    payload = "|".join(
        [
            (from_email or "").strip().lower(),
            (date or "").strip(),
            (subject or "").strip(),
            (body_prefix or "")[:500],
        ]
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def derive_rfc_thread_key(
    message_id: str | None,
    *,
    in_reply_to: str | None = None,
    references: str | None = None,
) -> str:
    """
    Cross-mailbox conversation key.

    Prefer References root (first id), else In-Reply-To, else own Message-ID.
    Falls back to a stable hash of the sorted id-set when needed.
    """
    refs = parse_message_id_list(references)
    if refs:
        return refs[0]

    irt = parse_message_id_list(in_reply_to)
    if irt:
        return irt[0]

    mid = normalize_message_id(message_id)
    if mid:
        return mid

    ids = sorted({*refs, *irt, *( [mid] if mid else [])})
    if ids:
        return hashlib.sha256("|".join(ids).encode("utf-8")).hexdigest()
    return hashlib.sha256(b"empty-thread").hexdigest()


def header_map(headers: list[dict[str, Any]] | dict[str, Any] | None) -> dict[str, str]:
    """Normalize Gmail payload headers or a plain dict to lowercased name → value."""
    if not headers:
        return {}
    if isinstance(headers, dict):
        return {str(k).lower(): ("" if v is None else str(v)) for k, v in headers.items()}
    out: dict[str, str] = {}
    for item in headers:
        name = str(item.get("name") or "").lower()
        if not name:
            continue
        out[name] = "" if item.get("value") is None else str(item.get("value"))
    return out


def get_header(headers: dict[str, str] | list[dict[str, Any]] | None, name: str) -> str | None:
    hm = header_map(headers) if not isinstance(headers, dict) else {
        str(k).lower(): ("" if v is None else str(v)) for k, v in headers.items()
    }
    val = hm.get(name.lower())
    return val if val else None


def _looks_like_email(addr: str) -> bool:
    """Reject display-name fragments and group syntax (undisclosed-recipients:;)."""
    a = addr.strip().lower()
    if not a or "@" not in a:
        return False
    if a.startswith("undisclosed-recipients"):
        return False
    local, _, domain = a.partition("@")
    if not local or not domain:
        return False
    # Angle brackets / quotes sometimes leak into addr
    if any(ch in a for ch in ('"', "<", ">", "(", ")")):
        return False
    return True


def filter_email_addrs(values: list[str] | None) -> list[str]:
    """Keep only real email addresses from a stored recipient list."""
    out: list[str] = []
    seen: set[str] = set()
    for raw in values or []:
        if not isinstance(raw, str):
            continue
        addr = raw.strip().lower()
        if not _looks_like_email(addr):
            continue
        if addr not in seen:
            seen.add(addr)
            out.append(addr)
    return out


def extract_address(value: str | None) -> str | None:
    if not value:
        return None
    _, addr = parseaddr(value)
    addr = (addr or "").strip().lower()
    if _looks_like_email(addr):
        return addr
    # Last resort: whole value if it is already a bare address
    fallback = value.strip().lower().strip("<>")
    return fallback if _looks_like_email(fallback) else None


def extract_address_list(value: str | None) -> list[str]:
    if not value:
        return []
    out: list[str] = []
    seen: set[str] = set()
    for _, addr in getaddresses([value]):
        addr = (addr or "").strip().lower()
        if not _looks_like_email(addr) or addr in seen:
            continue
        seen.add(addr)
        out.append(addr)
    return out


def recipients_from_raw(raw: Any) -> tuple[list[str], list[str]]:
    """Prefer To/Cc from raw_headers (correct for quoted display names); else stored lists.

    Historical ingest sometimes stored comma-split display names
    (``Sakthi, Siva``) instead of ``siva.sakthi@…``.
    """
    headers = getattr(raw, "raw_headers", None)
    hm = header_map(headers)
    if "to" in hm:
        to_emails = extract_address_list(hm.get("to"))
    else:
        to_emails = filter_email_addrs(getattr(raw, "to_emails", None))
    if "cc" in hm:
        cc_emails = extract_address_list(hm.get("cc"))
    else:
        cc_emails = filter_email_addrs(getattr(raw, "cc_emails", None))
    return to_emails, cc_emails


def repair_raw_recipients(raw: Any) -> bool:
    """Rewrite ``to_emails`` / ``cc_emails`` from headers when stored values differ.

    Returns True if the row was updated.
    """
    to_emails, cc_emails = recipients_from_raw(raw)
    stored_to = list(getattr(raw, "to_emails", None) or [])
    stored_cc = list(getattr(raw, "cc_emails", None) or [])
    changed = False
    if to_emails != stored_to:
        raw.to_emails = to_emails
        changed = True
    if cc_emails != stored_cc:
        raw.cc_emails = cc_emails
        changed = True
    return changed



_ORIGINAL_MSG_ID_HEADERS = (
    "x-original-message-id",
    "x-forwarded-message-id",
)


def recover_original_message_id(headers: dict[str, str] | list[dict[str, Any]] | None) -> str | None:
    """Prefer forwarded/original Message-ID headers when present (manual forwards)."""
    hm = header_map(headers)
    for key in _ORIGINAL_MSG_ID_HEADERS:
        recovered = normalize_message_id(hm.get(key))
        if recovered:
            return recovered
    return None


def resolve_rfc_message_id(headers: dict[str, str] | list[dict[str, Any]] | None) -> str | None:
    """Canonical Message-ID: recovered original if any, else Message-ID header."""
    recovered = recover_original_message_id(headers)
    if recovered:
        return recovered
    return normalize_message_id(get_header(headers, "message-id"))
