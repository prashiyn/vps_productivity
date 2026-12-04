#!/usr/bin/env python3
"""Repair raw_email.to_emails / cc_emails from raw_headers.

Historical ingest stored comma-split display names (e.g. sakthi, siva) when the
To header was `"Sakthi, Siva (Org)" <email@…>`. Re-parse headers and rewrite.
"""

from __future__ import annotations

import argparse

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.models.activity import RawEmail
from app.services.email_identity import repair_raw_recipients


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--limit", type=int, default=0, help="Max rows to scan (0=all)")
    args = parser.parse_args()

    settings = get_settings()
    engine = create_engine(settings.database_url)
    SessionLocal = sessionmaker(bind=engine)
    db: Session = SessionLocal()

    q = select(RawEmail).order_by(RawEmail.created_at.asc())
    if args.limit:
        q = q.limit(args.limit)
    rows = db.execute(q).scalars().all()

    scanned = 0
    updated = 0
    for raw in rows:
        scanned += 1
        before_to = list(raw.to_emails or [])
        if not repair_raw_recipients(raw):
            continue
        updated += 1
        if updated <= 20:
            print(f"{raw.id}: to {before_to!r} -> {list(raw.to_emails)!r}")

    if args.dry_run:
        db.rollback()
        print(f"dry-run: would update {updated} of {scanned}")
    else:
        db.commit()
        print(f"updated {updated} of {scanned}")
    db.close()


if __name__ == "__main__":
    main()
