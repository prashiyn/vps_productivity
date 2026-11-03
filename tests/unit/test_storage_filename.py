"""Tests for MinIO-safe attachment filename sanitization."""

from __future__ import annotations

from starlette.responses import Response

from app.services.download_headers import content_disposition_attachment
from app.services.ingest import _safe_storage_filename


def test_safe_storage_filename_strips_controls_and_slashes():
    assert "/" not in _safe_storage_filename("a/b\\c.txt")
    assert "\0" not in _safe_storage_filename("x\0y.pdf")
    assert _safe_storage_filename("normal-file_1.pdf") == "normal-file_1.pdf"


def test_safe_storage_filename_non_ascii():
    out = _safe_storage_filename("报价单.xlsx")
    assert out.endswith(".xlsx") or "." in out
    assert all(ord(c) < 127 for c in out)


def test_safe_storage_filename_empty():
    assert _safe_storage_filename("") == "attachment"
    assert _safe_storage_filename("   ") == "attachment"


def test_unicode_hyphen_download_header_is_latin1():
    header = content_disposition_attachment("EQ\u20102104.docx")
    header.encode("latin-1")
    Response(content=b"x", headers={"Content-Disposition": header})
    assert "filename*=UTF-8''" in header
    assert "EQ%E2%80%902104.docx" in header
