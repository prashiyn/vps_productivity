"""Push PUBLICATIONS emails to RAGFlow, then delete the local copy.

One object at a time: pick article links with Ollama, fetch those pages,
upload markdown, and wait until RAGFlow has chunked the file. The local
business object and its emails are removed only after that ingest succeeds.
A ledger row (not the article text) stops the same URL being uploaded again.
"""

from __future__ import annotations

import json
import logging
import time
import uuid
from dataclasses import dataclass
from typing import Any

import httpx
from sqlalchemy import delete, func, select, text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.activity import Document, EmailThread, RawEmail
from app.models.business_object import BusinessObject
from app.services import storage
from app.services.publication_markdown import (
    canonical_url,
    extract_anchors,
    file_slug,
    html_to_markdown,
    is_noise_url,
)
from app.services.ragflow_client import (
    RagflowClient,
    RagflowError,
    ingestion_failed,
    ingestion_succeeded,
)

logger = logging.getLogger(__name__)

_MIN_MARKDOWN = 400
_MAX_LINKS_FOR_MODEL = 40
_FETCH_TIMEOUT = 25.0
_PARSE_TIMEOUT_S = 900
_LEDGER = "ragflow_publication_push"


@dataclass
class ArticleDoc:
    source_key: str
    filename: str
    markdown: str
    title: str


def ensure_ledger(db: Session) -> None:
    db.execute(
        text(
            f"""
            CREATE TABLE IF NOT EXISTS {_LEDGER} (
                source_key text PRIMARY KEY,
                object_id uuid,
                object_code text,
                document_name text,
                ragflow_document_id text,
                status text NOT NULL,
                chunk_count integer,
                detail text,
                updated_at timestamptz NOT NULL DEFAULT now()
            )
            """
        )
    )
    db.commit()


def _ledger_row(db: Session, source_key: str) -> dict[str, Any] | None:
    row = db.execute(
        text(
            f"""
            SELECT source_key, status, ragflow_document_id, document_name
            FROM {_LEDGER} WHERE source_key = :key
            """
        ),
        {"key": source_key},
    ).mappings().first()
    return dict(row) if row else None


def _save_ledger(db: Session, **fields: Any) -> None:
    db.execute(
        text(
            f"""
            INSERT INTO {_LEDGER} (
                source_key, object_id, object_code, document_name,
                ragflow_document_id, status, chunk_count, detail, updated_at
            ) VALUES (
                :source_key, :object_id, :object_code, :document_name,
                :ragflow_document_id, :status, :chunk_count, :detail, now()
            )
            ON CONFLICT (source_key) DO UPDATE SET
                object_id = EXCLUDED.object_id,
                object_code = EXCLUDED.object_code,
                document_name = EXCLUDED.document_name,
                ragflow_document_id = EXCLUDED.ragflow_document_id,
                status = EXCLUDED.status,
                chunk_count = EXCLUDED.chunk_count,
                detail = EXCLUDED.detail,
                updated_at = now()
            """
        ),
        {
            "source_key": fields["source_key"],
            "object_id": fields.get("object_id"),
            "object_code": fields.get("object_code"),
            "document_name": fields.get("document_name"),
            "ragflow_document_id": fields.get("ragflow_document_id"),
            "status": fields["status"],
            "chunk_count": fields.get("chunk_count"),
            "detail": fields.get("detail"),
        },
    )
    db.commit()


def publication_objects(db: Session, *, limit: int = 0) -> list[BusinessObject]:
    q = (
        select(BusinessObject)
        .where(BusinessObject.primary_category == "PUBLICATIONS")
        .order_by(BusinessObject.created_at.asc())
    )
    if limit > 0:
        q = q.limit(limit)
    return list(db.execute(q).scalars().all())


def representative_email(db: Session, object_id: uuid.UUID) -> RawEmail | None:
    rows = list(
        db.execute(
            select(RawEmail)
            .where(RawEmail.object_id == object_id)
            .order_by(func.length(RawEmail.body_html).desc().nulls_last())
        ).scalars()
    )
    return rows[0] if rows else None


def candidate_links(html: str) -> list[dict[str, str]]:
    """Anchors worth showing to the model. Social hosts are omitted. Trackers stay, with their anchor text, so the model can reject share and signup links before any request is made."""
    chosen: list[dict[str, str]] = []
    seen: set[str] = set()
    for anchor in extract_anchors(html):
        url = anchor["url"]
        if is_noise_url(url):
            continue
        key = canonical_url(url)
        if key in seen:
            continue
        seen.add(key)
        chosen.append(anchor)
    chosen.sort(key=lambda item: len(item.get("text") or ""), reverse=True)
    return chosen[:_MAX_LINKS_FOR_MODEL]


def fetch_article(client: httpx.Client, url: str, *, max_hops: int = 6) -> httpx.Response | None:
    """Open one chosen link. Stop before a social or other non-article destination.

    Redirects are followed one hop at a time. A tracker that points at Facebook
    is not downloaded. HEAD is not used: some newsletter trackers answer 404 to
    HEAD and 302 to GET.
    """
    current = url
    for _ in range(max_hops):
        if is_noise_url(current):
            return None
        try:
            response = client.get(current, follow_redirects=False)
        except httpx.HTTPError:
            return None
        if response.status_code in {301, 302, 303, 307, 308}:
            location = response.headers.get("location")
            if not location:
                return None
            current = str(httpx.URL(current).join(location))
            continue
        if is_noise_url(str(response.url)):
            return None
        return response
    return None


def select_article_urls(ollama_base: str, model: str, subject: str, links: list[dict[str, str]]) -> list[str]:
    if not links:
        return []
    lines = [f"{i}. {item['url']} | {item.get('text') or ''}" for i, item in enumerate(links)]
    payload = {
        "model": model,
        "think": False,
        "stream": False,
        "format": "json",
        "messages": [
            {
                "role": "system",
                "content": (
                    "You pick publication article links from a newsletter. "
                    "Return JSON {\"keep\": [indexes]} for links that are the article itself. "
                    "Drop subscribe, advertise, account, social, app-download, and site-home links. "
                    "Keep news, journal, notice, and magazine article URLs."
                ),
            },
            {
                "role": "user",
                "content": f"Subject: {subject or '(none)'}\n" + "\n".join(lines),
            },
        ],
        "options": {"temperature": 0, "num_predict": 400},
    }
    with httpx.Client(timeout=180.0) as client:
        response = client.post(f"{ollama_base.rstrip('/')}/api/chat", json=payload)
        response.raise_for_status()
        content = ((response.json().get("message") or {}).get("content") or "").strip()
    try:
        parsed = json.loads(content)
    except json.JSONDecodeError:
        logger.warning("Ollama link selection was not JSON")
        return []
    keep = parsed.get("keep") if isinstance(parsed, dict) else None
    if not isinstance(keep, list):
        return []
    urls: list[str] = []
    for index in keep:
        try:
            idx = int(index)
        except (TypeError, ValueError):
            continue
        if 0 <= idx < len(links):
            urls.append(links[idx]["url"])
    return urls


def _article_markdown(title: str, url: str, page_html: str, *, subject: str, code: str) -> str:
    body = html_to_markdown(page_html)
    header = f"# {title or subject or 'Publication'}\n\nSource: {url}\nWCT: {code}\n\n"
    return header + body


def build_documents(
    *,
    code: str,
    subject: str,
    email_html: str,
    article_pages: list[tuple[str, str, str]],
) -> list[ArticleDoc]:
    """article_pages is (canonical_url, title, html)."""
    docs: list[ArticleDoc] = []
    for url, title, page_html in article_pages:
        markdown = _article_markdown(title, url, page_html, subject=subject, code=code)
        if len(markdown) < _MIN_MARKDOWN:
            continue
        docs.append(
            ArticleDoc(
                source_key=url,
                filename=f"{code}--{file_slug(url)}.md",
                markdown=markdown,
                title=title or subject or url,
            )
        )
    if docs:
        return docs
    body = html_to_markdown(email_html)
    markdown = f"# {subject or code}\n\nWCT: {code}\n\n{body}"
    if len(markdown) < _MIN_MARKDOWN:
        return []
    return [
        ArticleDoc(
            source_key=f"email:{code}",
            filename=f"{code}--email.md",
            markdown=markdown,
            title=subject or code,
        )
    ]


def _object_has_done(db: Session, object_id: uuid.UUID) -> bool:
    found = db.execute(
        text(f"SELECT 1 FROM {_LEDGER} WHERE object_id = :object_id AND status = 'done' LIMIT 1"),
        {"object_id": object_id},
    ).first()
    return found is not None


def wait_until_ingested(client: RagflowClient, dataset_id: str, document_id: str) -> dict[str, Any]:
    deadline = time.time() + _PARSE_TIMEOUT_S
    last: dict[str, Any] = {}
    while time.time() < deadline:
        last = client.document(dataset_id, document_id)
        if ingestion_succeeded(last):
            return last
        if ingestion_failed(last):
            raise RagflowError(f"RAGFlow parse failed for {document_id}: {last.get('progress_msg')}")
        time.sleep(5)
    raise TimeoutError(f"RAGFlow parse timed out for {document_id}: {last.get('progress')}")


def delete_local_publication(db: Session, object_id: uuid.UUID) -> None:
    """Remove the publication object, its emails, and stored attachment bytes."""
    refs = list(
        db.execute(select(Document.storage_ref).where(Document.object_id == object_id)).scalars()
    )
    for ref in refs:
        if ref:
            storage.delete_ref(ref)
    raws = list(db.execute(select(RawEmail).where(RawEmail.object_id == object_id)).scalars())
    thread_ids = {raw.thread_id for raw in raws if raw.thread_id}
    raw_ids = [raw.id for raw in raws]
    if raw_ids:
        db.execute(delete(RawEmail).where(RawEmail.id.in_(raw_ids)))
        db.flush()
    db.execute(delete(BusinessObject).where(BusinessObject.id == object_id))
    db.flush()
    for thread_id in thread_ids:
        left = db.scalar(
            select(func.count()).select_from(RawEmail).where(RawEmail.thread_id == thread_id)
        )
        if not left:
            db.execute(delete(EmailThread).where(EmailThread.id == thread_id))
    db.commit()


def export_object(
    db: Session,
    obj: BusinessObject,
    *,
    ragflow: RagflowClient,
    dataset_id: str,
    http: httpx.Client,
    dry_run: bool,
    keep: bool,
) -> str:
    """Return a short status: deleted, kept, skipped, dry-run, or failed."""
    settings = get_settings()
    email = representative_email(db, obj.id)
    if email is None or not (email.body_html or email.body_text):
        return "skipped-empty"

    html = email.body_html or ""
    # Ask the model about anchor text first. Do not open the links yet.
    links = candidate_links(html)
    selected = select_article_urls(
        settings.ollama_base_url,
        settings.ollama_link_model,
        obj.title or email.subject or "",
        links,
    )
    selected_titles = {item["url"]: item.get("text") or "" for item in links}

    pages: list[tuple[str, str, str]] = []
    blockers: list[str] = []
    seen_pages: set[str] = set()
    for url in selected:
        response = fetch_article(http, url)
        if response is None:
            continue
        try:
            final = str(response.url)
            if is_noise_url(final):
                continue
            key = canonical_url(final)
            if key in seen_pages:
                continue
            seen_pages.add(key)
            prior = _ledger_row(db, key)
            if prior and prior["status"] in {"done", "skipped"}:
                continue
            if response.status_code in {404, 410}:
                if not dry_run:
                    _save_ledger(
                        db,
                        source_key=key,
                        object_id=obj.id,
                        object_code=obj.code,
                        status="skipped",
                        detail=f"http {response.status_code}",
                    )
                continue
            if response.status_code >= 400:
                blockers.append(f"{key}: http {response.status_code}")
                if not dry_run:
                    _save_ledger(
                        db,
                        source_key=key,
                        object_id=obj.id,
                        object_code=obj.code,
                        status="failed",
                        detail=f"http {response.status_code}",
                    )
                continue
            title = selected_titles.get(url) or ""
            pages.append((key, title, response.text))
        finally:
            response.close()

    subject = obj.title or email.subject or ""
    email_html = html or f"<p>{email.body_text or ''}</p>"
    already_done = _object_has_done(db, obj.id)
    if pages:
        docs = build_documents(
            code=obj.code, subject=subject, email_html=email_html, article_pages=pages
        )
    elif blockers or already_done:
        docs = []
    else:
        docs = build_documents(
            code=obj.code, subject=subject, email_html=email_html, article_pages=[]
        )
    # Drop docs already ingested.
    pending = []
    for doc in docs:
        prior = _ledger_row(db, doc.source_key)
        if prior and prior["status"] == "done":
            continue
        pending.append(doc)
    pages.clear()

    if dry_run:
        logger.info(
            "%s dry-run links=%d articles=%d pending=%d",
            obj.code,
            len(links),
            len(pages),
            len(pending),
        )
        return "dry-run"

    ingested = _object_has_done(db, obj.id) or already_done
    if not pending and not blockers and ingested:
        if not keep:
            delete_local_publication(db, obj.id)
            return "deleted"
        return "kept"
    if not pending:
        return "kept"

    for doc in pending:
        prior = _ledger_row(db, doc.source_key) or {}
        document_id = prior.get("ragflow_document_id")
        if document_id:
            try:
                current = ragflow.document(dataset_id, document_id)
            except RagflowError:
                current = None
            if current and ingestion_succeeded(current):
                _save_ledger(
                    db,
                    source_key=doc.source_key,
                    object_id=obj.id,
                    object_code=obj.code,
                    document_name=doc.filename,
                    ragflow_document_id=document_id,
                    status="done",
                    chunk_count=int(current.get("chunk_count") or 0),
                )
                doc.markdown = ""
                continue
            if current is not None and not ingestion_failed(current):
                try:
                    if float(current.get("progress") or 0) > 0:
                        finished = wait_until_ingested(ragflow, dataset_id, document_id)
                        _save_ledger(
                            db,
                            source_key=doc.source_key,
                            object_id=obj.id,
                            object_code=obj.code,
                            document_name=doc.filename,
                            ragflow_document_id=document_id,
                            status="done",
                            chunk_count=int(finished.get("chunk_count") or 0),
                        )
                        doc.markdown = ""
                        continue
                except (TypeError, ValueError):
                    pass
            if current is None:
                document_id = None
        if not document_id:
            document_id = ragflow.upload_markdown(dataset_id, doc.filename, doc.markdown)
            _save_ledger(
                db,
                source_key=doc.source_key,
                object_id=obj.id,
                object_code=obj.code,
                document_name=doc.filename,
                ragflow_document_id=document_id,
                status="uploaded",
            )
        ragflow.parse(dataset_id, document_id)
        finished = wait_until_ingested(ragflow, dataset_id, document_id)
        chunks = int(finished.get("chunk_count") or 0)
        _save_ledger(
            db,
            source_key=doc.source_key,
            object_id=obj.id,
            object_code=obj.code,
            document_name=doc.filename,
            ragflow_document_id=document_id,
            status="done",
            chunk_count=chunks,
        )
        logger.info("%s ingested %s chunks=%s", obj.code, doc.filename, chunks)
        doc.markdown = ""

    if blockers:
        logger.warning("%s kept; %d link(s) still failing", obj.code, len(blockers))
        return "kept"
    if not keep:
        delete_local_publication(db, obj.id)
        return "deleted"
    return "kept"
