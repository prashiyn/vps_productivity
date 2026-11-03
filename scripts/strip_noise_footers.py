#!/usr/bin/env python3
"""Backfill: remove known VAPOR Degreasing / Machine Maker signature noise from raw_email.

Usage (backend container):
  python /app/scripts/strip_noise_footers.py --dry-run
  python /app/scripts/strip_noise_footers.py --apply
"""

from __future__ import annotations

import argparse
import sys

from sqlalchemy import or_, select

from app.core.db import SessionLocal
from app.models.activity import RawEmail
from app.services.email_body_clean import strip_noise_footers

_MARKERS = (
    "%VAPOR Degreasing%",
    # Truncated / wrapped URLs may omit the trailing -0512 segment.
    "%themachinemaker.com/technologies/industrial-machine-cleaning%",
    "%Request you to click on below link%",
)


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--dry-run", action="store_true", default=True)
    p.add_argument("--apply", action="store_true")
    p.add_argument("--limit", type=int, default=0)
    args = p.parse_args()
    dry_run = not args.apply

    db = SessionLocal()
    try:
        q = select(RawEmail).where(
            or_(
                RawEmail.body_text.ilike(_MARKERS[0]),
                RawEmail.body_text.ilike(_MARKERS[1]),
                RawEmail.body_text.ilike(_MARKERS[2]),
                RawEmail.body_html.ilike(_MARKERS[0]),
                RawEmail.body_html.ilike(_MARKERS[1]),
                RawEmail.body_html.ilike(_MARKERS[2]),
            )
        )
        if args.limit:
            q = q.limit(args.limit)
        rows = list(db.execute(q).scalars().all())
        changed = 0
        for raw in rows:
            new_text = strip_noise_footers(raw.body_text)
            new_html = strip_noise_footers(raw.body_html)
            touched = False
            if (raw.body_text or "") != (new_text or ""):
                if not dry_run:
                    raw.body_text = new_text
                touched = True
            if raw.body_html and (raw.body_html or "") != (new_html or ""):
                if not dry_run:
                    raw.body_html = new_html or ""
                touched = True
            if touched:
                changed += 1
        if not dry_run and changed:
            db.commit()
        print(f"matched={len(rows)} changed={changed} dry_run={dry_run}")
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
