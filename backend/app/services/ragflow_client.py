"""RAGFlow dataset HTTP API (v1). Built-in chunking, not an ingestion pipeline."""

from __future__ import annotations

from typing import Any

import httpx


class RagflowError(RuntimeError):
    pass


class RagflowClient:
    def __init__(self, base_url: str, api_key: str, *, timeout: float = 120.0) -> None:
        if not api_key:
            raise RagflowError("RAGFLOW_API_KEY is not set")
        self._base = base_url.rstrip("/")
        self._http = httpx.Client(
            base_url=self._base,
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=timeout,
        )

    def close(self) -> None:
        self._http.close()

    def _data(self, response: httpx.Response) -> Any:
        response.raise_for_status()
        body = response.json()
        if body.get("code") not in (0, None):
            raise RagflowError(body.get("message") or f"RAGFlow code {body.get('code')}")
        return body.get("data")

    def dataset_id(self, name: str) -> str:
        data = self._data(
            self._http.get(
                "/api/v1/datasets",
                params={"name": name, "page": 1, "page_size": 30},
            )
        )
        rows = data if isinstance(data, list) else (data or {}).get("docs") or []
        for row in rows:
            if (row.get("name") or "") == name:
                dataset_id = row.get("id")
                if dataset_id:
                    return str(dataset_id)
        raise RagflowError(f"RAGFlow dataset {name!r} was not found")

    def upload_markdown(self, dataset_id: str, filename: str, markdown: str) -> str:
        response = self._http.post(
            f"/api/v1/datasets/{dataset_id}/documents",
            files={"file": (filename, markdown.encode("utf-8"), "text/markdown")},
        )
        data = self._data(response)
        if not isinstance(data, list) or not data or not data[0].get("id"):
            raise RagflowError(f"Upload of {filename} did not return a document id")
        return str(data[0]["id"])

    def parse(self, dataset_id: str, document_id: str) -> None:
        self._data(
            self._http.post(
                f"/api/v1/datasets/{dataset_id}/chunks",
                json={"document_ids": [document_id]},
            )
        )

    def document(self, dataset_id: str, document_id: str) -> dict[str, Any]:
        data = self._data(
            self._http.get(
                f"/api/v1/datasets/{dataset_id}/documents",
                params={"id": document_id, "page": 1, "page_size": 1},
            )
        )
        rows = (data or {}).get("docs") if isinstance(data, dict) else data
        if not rows:
            raise RagflowError(f"Document {document_id} not found")
        return rows[0]


def ingestion_succeeded(doc: dict[str, Any]) -> bool:
    """This RAGFlow build leaves `run` empty. Done means progress 1 and a chunk."""
    run = str(doc.get("run") or "").upper()
    if run in {"FAIL", "CANCEL", "4", "2"}:
        return False
    try:
        progress = float(doc.get("progress") or 0)
    except (TypeError, ValueError):
        progress = 0.0
    try:
        chunks = int(doc.get("chunk_count") or 0)
    except (TypeError, ValueError):
        chunks = 0
    if run in {"DONE", "3"} and chunks >= 1:
        return True
    return progress >= 1.0 and chunks >= 1


def ingestion_failed(doc: dict[str, Any]) -> bool:
    run = str(doc.get("run") or "").upper()
    return run in {"FAIL", "CANCEL", "4", "2"}
