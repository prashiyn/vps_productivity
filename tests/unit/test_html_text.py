"""Tests for HTML → plain text extraction used by ingest / backfill."""

from app.services.html_text import html_to_text


def test_html_to_text_basic():
    assert html_to_text("<p>Hello <b>world</b></p>") == "Hello world"


def test_html_to_text_skips_script_style():
    html = "<html><head><style>.x{}</style></head><body><p>Hi</p><script>x()</script></body></html>"
    assert html_to_text(html) == "Hi"


def test_html_to_text_empty_shell():
    assert html_to_text('<div dir="ltr"><br></div>') == ""
    assert html_to_text(None) == ""
    assert html_to_text("   ") == ""


def test_html_to_text_block_breaks():
    text = html_to_text("<div>Line1</div><div>Line2<br>Line3</div>")
    assert "Line1" in text
    assert "Line2" in text
    assert "Line3" in text


def test_html_to_text_preserves_anchor_href():
    text = html_to_text('<p>See <a href="https://example.com/quote">this quote</a> please</p>')
    assert "this quote" in text
    assert "https://example.com/quote" in text


def test_html_to_text_skips_duplicate_url_as_label():
    text = html_to_text('<a href="https://example.com">https://example.com</a>')
    assert text.count("https://example.com") == 1
