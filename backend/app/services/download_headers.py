"""HTTP download headers that stay latin-1 safe."""

from __future__ import annotations

from urllib.parse import quote


def content_disposition_attachment(filename: str | None) -> str:
    """Attachment disposition with an ASCII filename and a UTF-8 filename*.

    Starlette encodes response headers as latin-1. A name such as ``EQ‐2104.docx``
    (Unicode hyphen) raises UnicodeEncodeError while building the response, which
    the browser reports as a failed fetch.
    """
    cleaned = (filename or "attachment").replace('"', "_").replace("\\", "_")
    cleaned = "".join(ch if ch >= " " else " " for ch in cleaned).strip() or "attachment"
    ascii_name = cleaned.encode("ascii", "ignore").decode("ascii").strip() or "attachment"
    if ascii_name in {".", ".."}:
        ascii_name = "attachment"
    encoded = quote(cleaned, safe="")
    header = f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{encoded}"
    header.encode("latin-1")
    return header
