"""Publication link cleanup and RAGFlow ingest signals."""

from __future__ import annotations

import httpx

from app.services.publication_export import fetch_article
from app.services.publication_markdown import (
    canonical_url,
    extract_anchors,
    html_to_markdown,
    is_noise_url,
)
from app.services.ragflow_client import ingestion_failed, ingestion_succeeded


def test_noise_and_canonical_url():
    assert is_noise_url("https://twitter.com/etauto")
    assert is_noise_url("https://news.example.com/unsub.png")
    assert not is_noise_url("https://auto.economictimes.indiatimes.com/news/auto/story")
    assert (
        canonical_url("https://WWW.Example.com/news/story/?utm_source=nl&id=1")
        == "https://example.com/news/story?id=1"
    )


def test_extract_anchors_keeps_text_and_dedupes():
    html = """
    <a href="https://example.com/a">First story</a>
    <a href="https://example.com/a">First story again</a>
    <a href="mailto:ed@example.com">mail</a>
    """
    anchors = extract_anchors(html)
    assert [a["url"] for a in anchors] == ["https://example.com/a"]
    assert anchors[0]["text"] == "First story"


def test_html_to_markdown_drops_script():
    html = "<html><script>secret</script><p>Visible article sentence.</p></html>"
    text = html_to_markdown(html)
    assert "Visible article sentence." in text
    assert "secret" not in text


def test_fetch_article_stops_before_a_social_page():
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(302, headers={"location": "https://www.facebook.com/share.php?u=1"})

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        assert fetch_article(client, "https://t.e2ma.net/share/outbound/f/76f2qh") is None
    assert seen == ["https://t.e2ma.net/share/outbound/f/76f2qh"]


def test_fetch_article_follows_a_content_redirect_once():
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        if request.url.host == "t.e2ma.net":
            return httpx.Response(
                302,
                headers={"location": "https://bfksolutions.com/the-quest-for-new-cleaning-equipment/"},
            )
        return httpx.Response(200, text="<p>Article body</p>")

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        response = fetch_article(client, "https://t.e2ma.net/click/76f2qh/js0pbibe/zk9rap")
    assert response is not None
    assert response.status_code == 200
    assert [httpx.URL(url).host for url in seen] == ["t.e2ma.net", "bfksolutions.com"]


def test_ingestion_requires_a_chunk():
    assert ingestion_succeeded({"run": None, "progress": 1, "chunk_count": 1})
    assert not ingestion_succeeded({"run": None, "progress": 1, "chunk_count": 0})
    assert not ingestion_succeeded({"run": None, "progress": 0.8, "chunk_count": 0})
    assert ingestion_failed({"run": "FAIL", "progress": 0.2, "chunk_count": 0})
    assert not ingestion_failed({"run": None, "progress": 0.8, "chunk_count": 0})
