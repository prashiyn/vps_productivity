"""Unit tests for category → summary-family mapping (docs/09)."""

import pytest

from app.ai.summary_families import (
    FAMILY_PROMPT_FILES,
    PROMPTS_DIR,
    SUMMARY_FAMILY_MAP,
    get_summary_prompt,
    resolve_summary_family,
)
from app.schemas.ai_contracts import CLASSIFICATION_CATEGORIES


def test_every_category_is_mapped():
    for cat in CLASSIFICATION_CATEGORIES:
        assert cat in SUMMARY_FAMILY_MAP, f"missing map for {cat}"


def test_family_prompt_files_exist():
    for family, filename in FAMILY_PROMPT_FILES.items():
        path = PROMPTS_DIR / filename
        assert path.is_file(), f"missing prompt for {family}: {path}"


def test_rfq_routes_to_commercial_business():
    assert resolve_summary_family("RFQ") == "commercial_business"
    assert resolve_summary_family("INQUIRY") == "commercial_business"


def test_service_request_routes_to_service_complaints():
    assert resolve_summary_family("SERVICE_REQUEST") == "service_complaints"
    assert resolve_summary_family("COMPLAINT") == "service_complaints"


def test_supplier_and_information_families():
    assert resolve_summary_family("SUPPLIER_QUOTATION") == "supplier_procurement"
    assert resolve_summary_family("INFORMATION") == "information_internal"
    assert resolve_summary_family("UNKNOWN") == "personal_irrelevant_unknown"


def test_invalid_category_fails_loudly():
    with pytest.raises(ValueError, match="No summary family"):
        resolve_summary_family("NOT_A_REAL_CATEGORY")


def test_get_summary_prompt_composes_layers():
    system, family = get_summary_prompt("RFQ")
    assert family == "commercial_business"
    assert "SUMMARY FAMILY" in system
    assert "PRODUCTION OUTPUT CONTRACT" in system
    assert "commercial_business" in system.lower() or "RFQ" in system
