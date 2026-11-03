"""Strip known marketing / signature noise from email bodies before AI + UI.

Company outbound mail often appends a fixed VAPOR Degreasing promo line and URL.
Models treat that as content and skew summaries / classification.

Quoted replies may inject `>` / soft line-breaks mid-phrase; URLDefense may wrap
the Machine Maker link — matching must tolerate that.
"""

from __future__ import annotations

import re


def _flex_words(phrase: str) -> str:
    """Join words so whitespace, `>`, soft breaks, and light markup can sit between them."""
    parts = phrase.split()
    gap = r"[\s\|>*'\"`]*"
    return gap.join(re.escape(p) for p in parts)


_VAPOR_FOOTER_RE = re.compile(
    _flex_words(
        "Request you to click on below link for our latest information about VAPOR Degreasing"
    )
    + r"\.?",
    re.IGNORECASE,
)

# Bare URL, line-wrapped (`-vp` + `s-technology` or `-vps` + `-technology`), URLDefense.
_MACHINEMAKER_URL_RE = re.compile(
    r"<?(?:https?://[^\s<>\"']*?)?"
    r"themachinemaker\.com/technologies/industrial-machine-cleaning"
    r"(?:"
    r"[\s\|>*'\"`]*-?vps"
    r"|[\s\|>*'\"`]*-?vp[\s\|>*'\"`]*s"
    r")?"
    r"(?:[\s\|>*'\"`]*-?technology)?"
    r"(?:[\s\|>*'\"`]*-?0512)?"
    r"[^\s<>\"']*>?",
    re.IGNORECASE,
)

_MULTI_BLANK_RE = re.compile(r"\n{3,}")
_MULTI_SPACE_RE = re.compile(r"[ \t]{2,}")


def strip_noise_footers(text: str | None) -> str | None:
    """Remove known signature promo lines/URLs from plain or HTML-ish text."""
    if text is None:
        return None
    if not text:
        return text
    out = _VAPOR_FOOTER_RE.sub("", text)
    out = _MACHINEMAKER_URL_RE.sub("", out)
    out = _MULTI_SPACE_RE.sub(" ", out)
    out = _MULTI_BLANK_RE.sub("\n\n", out)
    return out.strip()


def body_text_for_ai(body_text: str | None) -> str | None:
    """Body passed into classify / extract / summarize prompts."""
    return strip_noise_footers(body_text)
