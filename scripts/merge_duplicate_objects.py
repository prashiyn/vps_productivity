#!/usr/bin/env python3
"""Merge duplicate business objects using the same gates as live ingest/apply.

Modes:
  gmail  — same mailbox + gmail_thread_id → ≥2 objects
  near   — soft create-gate: from + distinctive subject + body fingerprint
           + time window + overlapping To/CC recipients
  all    — gmail first, then near (default)

Usage:
  python /app/scripts/merge_duplicate_objects.py --dry-run
  python /app/scripts/merge_duplicate_objects.py --dry-run --mode near
  python /app/scripts/merge_duplicate_objects.py --apply --mode all
  python /app/scripts/merge_duplicate_objects.py --apply --mode near --limit 50
"""

from __future__ import annotations

import argparse
import json
import sys

from app.core.db import SessionLocal
from app.services.duplicate_merge import (
    merge_all_gmail_thread_duplicates,
    merge_all_near_duplicate_objects,
)


def _print_report(label: str, report: dict) -> None:
    print(
        f"[{label}] clusters={report['clusters']} merged={report['merged']} "
        f"skipped={report.get('skipped', 0)} dry_run={report['dry_run']}"
    )
    for r in report["results"][:40]:
        detail = r.get("detail") or {}
        extra = ""
        if detail.get("subject"):
            extra = f" subj={detail['subject'][:50]!r}"
        print(
            f"  [{r['status']}] {r.get('survivor')} <- {r.get('losers')} "
            f"({r.get('mailbox')} / {r.get('gmail_thread_id') or '-'}){extra}"
        )
    if len(report["results"]) > 40:
        print(f"  ... {len(report['results']) - 40} more")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", default=True)
    parser.add_argument("--apply", action="store_true", help="Perform merges")
    parser.add_argument(
        "--mode",
        choices=["gmail", "near", "all"],
        default="all",
        help="Which duplicate signal to merge (default: all)",
    )
    parser.add_argument("--limit", type=int, default=0, help="Max clusters per mode (0=all)")
    parser.add_argument(
        "--codes",
        type=str,
        default="",
        help="Comma-separated object codes to constrain clusters",
    )
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    dry_run = not args.apply
    only = {c.strip() for c in args.codes.split(",") if c.strip()} or None
    limit = args.limit or None

    db = SessionLocal()
    try:
        reports: dict[str, dict] = {}
        if args.mode in ("gmail", "all"):
            reports["gmail"] = merge_all_gmail_thread_duplicates(
                db, dry_run=dry_run, limit=limit, only_codes=only
            )
            if not dry_run:
                db.commit()
        if args.mode in ("near", "all"):
            reports["near"] = merge_all_near_duplicate_objects(
                db, dry_run=dry_run, limit=limit, only_codes=only
            )
            if not dry_run:
                db.commit()

        if args.json:
            print(json.dumps(reports, indent=2, default=str))
        else:
            for label, report in reports.items():
                _print_report(label, report)
        return 0
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
