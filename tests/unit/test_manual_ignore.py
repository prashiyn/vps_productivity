"""Manual IGNORE / DUBIOUS classification is assignable and manual-only."""

from app.schemas.ai_contracts import (
    AI_CLASSIFICATION_CATEGORIES,
    IGNORE_CATEGORIES,
    MANUAL_ONLY_CATEGORIES,
)
from app.services.manual_classify import ASSIGNABLE_CATEGORIES


def test_ignore_is_manual_only_not_ai():
    assert "IGNORE" in MANUAL_ONLY_CATEGORIES
    assert "IGNORE" in IGNORE_CATEGORIES
    assert "IGNORE" not in AI_CLASSIFICATION_CATEGORIES
    assert "IGNORE" in ASSIGNABLE_CATEGORIES
    assert "PERSONAL" not in ASSIGNABLE_CATEGORIES
    assert "IRRELEVANT" not in ASSIGNABLE_CATEGORIES


def test_dubious_is_manual_only_and_assignable():
    assert "DUBIOUS" in MANUAL_ONLY_CATEGORIES
    assert "DUBIOUS" not in IGNORE_CATEGORIES
    assert "DUBIOUS" not in AI_CLASSIFICATION_CATEGORIES
    assert "DUBIOUS" in ASSIGNABLE_CATEGORIES


def test_ignore_resolves_summary_family():
    from app.ai.summary_families import resolve_summary_family

    assert resolve_summary_family("IGNORE") == "personal_irrelevant_unknown"
    assert resolve_summary_family("DUBIOUS") == "information_internal"
