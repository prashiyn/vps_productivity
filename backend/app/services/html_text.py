"""Convert HTML email bodies to plain text for storage / AI / UI."""

from __future__ import annotations

import html as html_lib
import re
from html.parser import HTMLParser


_BLOCK_TAGS = frozenset(
    {
        "p",
        "div",
        "br",
        "tr",
        "li",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "table",
        "thead",
        "tbody",
        "blockquote",
        "hr",
        "section",
        "header",
        "footer",
        "article",
    }
)
_SKIP_TAGS = frozenset({"script", "style", "head", "noscript", "svg", "title"})
_WS_RE = re.compile(r"[ \t\f\v]+")
_BLANK_RE = re.compile(r"\n{3,}")


class _HTMLTextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._chunks: list[str] = []
        self._skip_depth = 0
        # Stack of (href, text_start_index) for nested <a>
        self._link_stack: list[tuple[str, int]] = []

    def handle_starttag(self, tag: str, attrs) -> None:  # noqa: ANN001
        t = tag.lower()
        if t in _SKIP_TAGS:
            self._skip_depth += 1
            return
        if self._skip_depth:
            return
        if t in {"br", "hr"}:
            self._chunks.append("\n")
        elif t in _BLOCK_TAGS:
            self._chunks.append("\n")
        if t == "a":
            href = ""
            for k, v in attrs or []:
                if str(k).lower() == "href" and v:
                    href = str(v).strip()
                    break
            self._link_stack.append((href, len(self._chunks)))

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in _SKIP_TAGS and self._skip_depth:
            self._skip_depth -= 1
            return
        if self._skip_depth:
            return
        if t == "a" and self._link_stack:
            href, start = self._link_stack.pop()
            if href and not href.lower().startswith("javascript:"):
                link_text = "".join(self._chunks[start:]).strip()
                # Append URL when the visible text is not already the same URL
                if not link_text or (
                    link_text.rstrip("/") != href.rstrip("/")
                    and href not in link_text
                ):
                    self._chunks.append(f" <{href}>")
        if t in _BLOCK_TAGS and t not in {"br", "hr"}:
            self._chunks.append("\n")

    def handle_data(self, data: str) -> None:
        if self._skip_depth:
            return
        if data:
            self._chunks.append(data)

    def get_text(self) -> str:
        raw = "".join(self._chunks)
        raw = html_lib.unescape(raw)
        lines = [_WS_RE.sub(" ", line).strip() for line in raw.splitlines()]
        text = "\n".join(line for line in lines if line)
        return _BLANK_RE.sub("\n\n", text).strip()


def html_to_text(html: str | None) -> str:
    """Best-effort plain text from an HTML email body (stdlib only).

    Anchor hrefs are preserved as ``visible text <https://…>`` so links remain
    recoverable after HTML→text conversion.
    """
    if not html or not html.strip():
        return ""
    parser = _HTMLTextExtractor()
    try:
        parser.feed(html)
        parser.close()
    except Exception:
        # Extremely broken markup: strip tags coarsely
        stripped = re.sub(r"(?is)<(script|style).*?>.*?</\1>", " ", html)
        # Keep hrefs from anchors: <a href="URL">text</a> → text <URL>
        stripped = re.sub(
            r'(?is)<a\b[^>]*\bhref\s*=\s*["\']([^"\']+)["\'][^>]*>(.*?)</a>',
            lambda m: f"{re.sub(r'<[^>]+>', '', m.group(2))} <{m.group(1)}>",
            stripped,
        )
        stripped = re.sub(r"(?s)<[^>]+>", " ", stripped)
        return _BLANK_RE.sub("\n\n", html_lib.unescape(stripped)).strip()
    return parser.get_text()
