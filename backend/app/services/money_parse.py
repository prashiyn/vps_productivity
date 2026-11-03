"""Parse commercial amounts from Excel / free text into Decimal (INR).

Handles plain numbers, comma grouping, and Indian shorthand (L / Lac / Cr).
Blank / unparseable → None (caller skips).
"""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

# 1 Lakh = 100_000, 1 Crore = 10_000_000
_LAKH = Decimal("100000")
_CRORE = Decimal("10000000")

_UNIT_RE = re.compile(
    r"""
    ^\s*
    (?:₹|rs\.?|inr)?\s*
    (?P<num>
        \d{1,3}(?:,\d{2})+(?:\.\d+)?   # Indian: 25,00,000
      | \d{1,3}(?:,\d{3})+(?:\.\d+)?   # Western: 2,500,000
      | \d+(?:\.\d+)?                  # plain
    )
    \s*
    (?P<unit>
        crores?|crs?|cr\.?
      | lakhs?|lacs?|lac|lakh|l\.?
    )?
    \s*$
    """,
    re.IGNORECASE | re.VERBOSE,
)


def parse_money_inr(raw: object | None) -> Decimal | None:
    """Return INR Decimal, or None if blank / not understood."""
    if raw is None:
        return None
    if isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float, Decimal)):
        try:
            d = Decimal(str(raw))
        except (InvalidOperation, ValueError):
            return None
        if d < 0:
            return None
        return d.quantize(Decimal("0.01")) if d != d.to_integral_value() else d

    text = str(raw).strip()
    if not text or text in {"-", "—", "n/a", "NA", "N/A"}:
        return None

    m = _UNIT_RE.match(text)
    if not m:
        # Last resort: strip currency junk and commas
        cleaned = re.sub(r"[₹,\s]", "", text, flags=re.IGNORECASE)
        cleaned = re.sub(r"^(rs\.?|inr)", "", cleaned, flags=re.IGNORECASE)
        try:
            d = Decimal(cleaned)
        except (InvalidOperation, ValueError):
            return None
        if d < 0:
            return None
        return d

    num_s = m.group("num").replace(",", "")
    try:
        num = Decimal(num_s)
    except (InvalidOperation, ValueError):
        return None
    if num < 0:
        return None

    unit = (m.group("unit") or "").lower().rstrip(".")
    if unit.startswith("cr"):
        num *= _CRORE
    elif unit.startswith("l"):
        num *= _LAKH

    if num == num.to_integral_value():
        return num.to_integral_value()
    return num.quantize(Decimal("0.01"))
