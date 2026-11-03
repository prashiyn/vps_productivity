"""Turn a publication email into article links and markdown.

Link selection is deterministic here. The batch script asks Ollama which of the
remaining links are articles; this module only harvests, drops obvious chrome,
and converts HTML to markdown.
"""

from __future__ import annotations

import hashlib
import re
from html.parser import HTMLParser
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

_HREF_RE = re.compile(r"""href\s*=\s*["'](https?://[^"'>\s]+)["']""", re.I)
_ANCHOR_RE = re.compile(
    r"""<a\b[^>]*href\s*=\s*["'](https?://[^"'>\s]+)["'][^>]*>(.*?)</a>""",
    re.I | re.S,
)
_TAG_RE = re.compile(r"<[^>]+>")

# Hosts that are never the article.
NOISE_HOSTS = frozenset(
    {
        "twitter.com",
        "x.com",
        "facebook.com",
        "instagram.com",
        "linkedin.com",
        "youtube.com",
        "youtu.be",
        "fonts.googleapis.com",
        "fonts.gstatic.com",
        "api-esp-ap.piano.io",
    }
)
NOISE_HOST_SUFFIXES = (
    "piano.io",
    "doubleclick.net",
    "google-analytics.com",
    "googletagmanager.com",
)
TRACKER_HOST_BITS = (
    "omeclk.com",
    "hubspotlinks.com",
    "hubspotemail.net",
    "brevo.net",
    "govdelivery.com",
    "onelink.me",
    "sng.link",
    "dragonforms.com",
    "list-manage.com",
    "mailchimp.com",
    "mandrillapp.com",
    "e2ma.net",
)
_DROP_QUERY_PREFIXES = ("utm_", "mc_", "mkt_", "fbclid", "gclid", "_hs")


def host_of(url: str) -> str:
    host = (urlparse(url).hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    return host


def is_tracker(url: str) -> bool:
    host = host_of(url)
    return any(bit in host for bit in TRACKER_HOST_BITS)


def is_noise_url(url: str) -> bool:
    lowered = url.lower()
    if lowered.startswith("mailto:") or "unsubscribe" in lowered or "optout" in lowered:
        return True
    path = urlparse(url).path.lower()
    if path.endswith((".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".css", ".js", ".ico")):
        return True
    host = host_of(url)
    if host in NOISE_HOSTS or any(host.endswith(suffix) for suffix in NOISE_HOST_SUFFIXES):
        return True
    return False


def canonical_url(url: str) -> str:
    parsed = urlparse(url.strip())
    query = [
        (k, v)
        for k, v in parse_qsl(parsed.query, keep_blank_values=False)
        if not k.lower().startswith(_DROP_QUERY_PREFIXES) and k.lower() not in {"fbclid", "gclid"}
    ]
    host = (parsed.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    path = parsed.path or "/"
    if path != "/" and path.endswith("/"):
        path = path[:-1]
    return urlunparse((parsed.scheme.lower(), host, path, "", urlencode(query), ""))


def extract_anchors(html: str) -> list[dict[str, str]]:
    """Unique http(s) links with their anchor text, in document order."""
    if not html:
        return []
    seen: set[str] = set()
    out: list[dict[str, str]] = []
    for match in _ANCHOR_RE.finditer(html):
        url = match.group(1).strip()
        text = _TAG_RE.sub(" ", match.group(2))
        text = re.sub(r"\s+", " ", text).strip()
        if url in seen:
            continue
        seen.add(url)
        out.append({"url": url, "text": text[:240]})
    if out:
        return out
    for url in _HREF_RE.findall(html):
        if url in seen:
            continue
        seen.add(url)
        out.append({"url": url, "text": ""})
    return out


def file_slug(value: str, *, max_len: int = 48) -> str:
    digest = hashlib.sha256(value.encode("utf-8")).hexdigest()[:10]
    stem = re.sub(r"[^A-Za-z0-9._-]+", "-", value).strip("-")[:max_len]
    return f"{stem}-{digest}" if stem else digest


class _MarkdownParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._skip = 0
        self._href: str | None = None
        self._buf: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        if tag in {"script", "style", "noscript", "svg", "head"}:
            self._skip += 1
            return
        if self._skip:
            return
        if tag in {"p", "div", "section", "article", "tr", "h1", "h2", "h3", "h4", "br", "blockquote"}:
            self._buf.append("\n")
        if tag == "li":
            self._buf.append("\n- ")
        if tag in {"h1", "h2", "h3", "h4"}:
            self._buf.append("#" * int(tag[1]) + " ")
        if tag == "a":
            self._href = dict(attrs).get("href")

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in {"script", "style", "noscript", "svg", "head"} and self._skip:
            self._skip -= 1
            return
        if tag == "a":
            if self._href and self._href.startswith("http"):
                self._buf.append(f" ({self._href})")
            self._href = None
        if tag in {"p", "div", "li", "h1", "h2", "h3", "h4", "tr"}:
            self._buf.append("\n")

    def handle_data(self, data: str) -> None:
        if self._skip:
            return
        text = data.strip()
        if text:
            self._buf.append(text + " ")

    def markdown(self) -> str:
        raw = "".join(self._buf)
        raw = re.sub(r"[ \t]+\n", "\n", raw)
        raw = re.sub(r"\n{3,}", "\n\n", raw)
        raw = re.sub(r"[ \t]{2,}", " ", raw)
        return raw.strip()


def html_to_markdown(html: str) -> str:
    if not html or not html.strip():
        return ""
    parser = _MarkdownParser()
    try:
        parser.feed(html)
        parser.close()
    except Exception:
        text = _TAG_RE.sub(" ", html)
        return re.sub(r"\s+", " ", text).strip()
    return parser.markdown()
