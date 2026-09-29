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


def extract_address(value: str | None) -> str | None:
    if not value:
        return None
    _, addr = parseaddr(value)
    addr = (addr or value).strip().lower()
    return addr or None


def extract_address_list(value: str | None) -> list[str]:
    if not value:
        return []
    out: list[str] = []
    seen: set[str] = set()
    for _, addr in getaddresses([value]):
        addr = (addr or "").strip().lower()
        if addr and addr not in seen:
            seen.add(addr)
            out.append(addr)
    return out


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
