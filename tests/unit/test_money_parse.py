"""Indian / plain money parsing for quoted_value Excel cells."""

from decimal import Decimal

import pytest

from app.services.money_parse import parse_money_inr


@pytest.mark.parametrize(
    "raw,expected",
    [
        (None, None),
        ("", None),
        ("  ", None),
        ("-", None),
        (2500000, Decimal("2500000")),
        (2500000.5, Decimal("2500000.50")),
        ("2500000", Decimal("2500000")),
        ("25,00,000", Decimal("2500000")),
        ("2,500,000", Decimal("2500000")),
        ("₹ 25,00,000", Decimal("2500000")),
        ("Rs. 1500000", Decimal("1500000")),
        ("15L", Decimal("1500000")),
        ("15 L", Decimal("1500000")),
        ("15Lakh", Decimal("1500000")),
        ("15 Lakhs", Decimal("1500000")),
        ("30 Lac", Decimal("3000000")),
        ("2.8Cr", Decimal("28000000")),
        ("2.8 Cr", Decimal("28000000")),
        ("2.8 Crores", Decimal("28000000")),
        ("2.8CRORE", Decimal("28000000")),
        ("1 Cr", Decimal("10000000")),
    ],
)
def test_parse_money_inr(raw, expected):
    assert parse_money_inr(raw) == expected


def test_rejects_negative_and_garbage():
    assert parse_money_inr("-100") is None
    assert parse_money_inr("abc") is None
    assert parse_money_inr("not a price") is None
