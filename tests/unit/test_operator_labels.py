"""Unit tests for operator labels service."""

from __future__ import annotations

import pytest
from fastapi import HTTPException

from app.services.operator_labels import normalize_key, _normalize_config


def test_normalize_tag_key_lower():
    assert normalize_key("Strategic", kind="tag") == "strategic"
    assert normalize_key("follow-up", kind="tag") == "follow_up"


def test_normalize_category_key_upper():
    assert normalize_key("dubious", kind="category") == "DUBIOUS"


def test_normalize_key_rejects_bad():
    with pytest.raises(HTTPException):
        normalize_key("123bad", kind="tag")


def test_category_config_ignore():
    cfg = _normalize_config("category", {"ignore": True, "object_type": "information"})
    assert cfg == {"object_type": "information", "ignore": True}


def test_tag_config_empty():
    assert _normalize_config("tag", {"color": "red"}) == {}


def test_normalize_key_allows_underscore():
    assert normalize_key("follow_up", kind="tag") == "follow_up"
    assert normalize_key("HOLD_REVIEW", kind="category") == "HOLD_REVIEW"
