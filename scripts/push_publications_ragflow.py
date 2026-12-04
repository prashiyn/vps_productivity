#!/usr/bin/env python3
"""Push PUBLICATIONS emails to the RAGFlow dataset "Publications".

Incremental: a URL already marked done in ragflow_publication_push is not
uploaded again. After RAGFlow reports progress 1 and at least one chunk, the
local business object, its emails, and stored attachments are deleted.

One publication is finished (including the parse wait) before the next starts,
so local Ollama qwen3 and the RAGFlow embedding model are not run together.

From the repo root on the host:

  uv run --project backend python scripts/push_publications_ragflow.py --limit 1 --dry-run
  uv run --project backend python scripts/push_publications_ragflow.py

Inside the backend container (RAGFLOW_API_KEY must be in the container env):

  python /app/scripts/push_publications_ragflow.py --limit 1
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from pathlib import Path

# Host runs read .env, whose DATABASE_URL points at the compose hostname.
# Inside the backend container, RAGFlow and Ollama are on the host bridge.
if Path("/.dockerenv").exists():
    for _key, _port in (("RAGFLOW_BASE_URL", "9380"), ("OLLAMA_BASE_URL", "11434")):
        _value = os.environ.get(_key, "")
        if not _value or "127.0.0.1" in _value or "localhost" in _value:
            os.environ[_key] = f"http://172.17.0.1:{_port}"
else:
    sync = os.environ.get("DATABASE_URL_SYNC")
    current = os.environ.get("DATABASE_URL", "")
    if sync and ("@postgres:" in current or not current):
        os.environ["DATABASE_URL"] = sync
    s3 = os.environ.get("S3_ENDPOINT_URL", "")
    public = os.environ.get("S3_PUBLIC_ENDPOINT_URL")
    if public and "minio" in s3:
        os.environ["S3_ENDPOINT_URL"] = public

import httpx

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.services.publication_export import ensure_ledger, export_object, publication_objects
from app.services.ragflow_client import RagflowClient, RagflowError


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=0, help="Stop after this many publications (0 = all)")
    parser.add_argument("--dry-run", action="store_true", help="Select and fetch, but do not upload or delete")
    parser.add_argument("--keep", action="store_true", help="Ingest, but leave the publication in WCT")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    settings = get_settings()
    db = SessionLocal()
    ragflow: RagflowClient | None = None
    try:
        ensure_ledger(db)
        objects = publication_objects(db, limit=args.limit)
        logging.info("publications to consider: %d", len(objects))
        dataset_id = ""
        if not args.dry_run:
            ragflow = RagflowClient(settings.ragflow_base_url, settings.ragflow_api_key)
            dataset_id = ragflow.dataset_id(settings.ragflow_dataset_name)
            logging.info("dataset %s id=%s", settings.ragflow_dataset_name, dataset_id)
        counts: dict[str, int] = {}
        with httpx.Client(
            timeout=30.0,
            follow_redirects=False,
            headers={"User-Agent": "VPS-WCT-publications/1.0"},
        ) as http:
            for obj in objects:
                code = obj.code
                try:
                    if ragflow is None:
                        status = export_object(
                            db,
                            obj,
                            ragflow=RagflowClient("http://127.0.0.1", "dry-run"),
                            dataset_id="",
                            http=http,
                            dry_run=True,
                            keep=True,
                        )
                    else:
                        # Selects article links with qwen3, then downloads only those.
                        status = export_object(
                            db,
                            obj,
                            ragflow=ragflow,
                            dataset_id=dataset_id,
                            http=http,
                            dry_run=False,
                            keep=args.keep,
                        )
                except (RagflowError, TimeoutError, httpx.HTTPError) as exc:
                    logging.exception("%s failed: %s", code, exc)
                    status = "failed"
                    db.rollback()
                counts[status] = counts.get(status, 0) + 1
                logging.info("%s -> %s", code, status)
        logging.info("done %s", counts)
        return 0 if not counts.get("failed") else 1
    finally:
        if ragflow is not None:
            ragflow.close()
        db.close()


if __name__ == "__main__":
    sys.exit(main())
