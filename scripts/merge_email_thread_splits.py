#!/usr/bin/env python3
"""Merge active BOs that share one email_thread (same conversation, split objects)."""

from __future__ import annotations

import argparse
import sys
import uuid

from sqlalchemy import text

from app.core.db import SessionLocal
from app.services.duplicate_merge import MergeCluster, merge_cluster


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--dry-run", action="store_true", default=True)
    p.add_argument("--apply", action="store_true")
    args = p.parse_args()
    dry_run = not args.apply

    db = SessionLocal()
    try:
        rows = db.execute(
            text(
                """
                SELECT re.thread_id::text AS tid,
                       array_agg(DISTINCT re.object_id) AS object_ids,
                       array_agg(DISTINCT bo.code ORDER BY bo.code) AS codes
                FROM raw_email re
                JOIN business_object bo ON bo.id = re.object_id
                WHERE re.thread_id IS NOT NULL
                  AND bo.status NOT IN ('cancelled', 'completed')
                GROUP BY re.thread_id
                HAVING count(DISTINCT re.object_id) > 1
                """
            )
        ).mappings().all()
        print(f"thread_splits={len(rows)} dry_run={dry_run}")
        merged = 0
        for r in rows:
            oids = [uuid.UUID(str(x)) for x in (r["object_ids"] or [])]
            cluster = MergeCluster(
                mailbox="email_thread",
                gmail_thread_id=str(r["tid"]),
                object_ids=oids,
                codes=list(r["codes"] or []),
                signal="email_thread",
            )
            result = merge_cluster(
                db,
                cluster,
                dry_run=dry_run,
                reason="merged_email_thread_duplicate",
            )
            print(
                f"  [{result.get('status')}] {result.get('survivor')} <- "
                f"{result.get('losers')} thread={r['tid'][:8]}…"
            )
            if result.get("status") == "merged":
                merged += 1
        if not dry_run:
            db.commit()
        print(f"merged={merged}")
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
