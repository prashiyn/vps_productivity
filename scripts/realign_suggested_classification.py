#!/usr/bin/env python3
"""Realign Suggested-band objects to CATEGORY_TO_OBJECT_TYPE + optional force reclassify.

Step 1 (remap): set object_type from primary_category using the current map
  (no LLM). Fixes stale information/purchase_order mismatches after map changes.

Step 2 (reclassify): queue force_inplace classify_extract for raw emails in the
  Triage Suggested confidence band (0.80–auto) so AI can re-assess labels
  (e.g. PO subjects still labelled PURCHASE → PURCHASE_ORDER).

Usage (in backend container):
  python /app/scripts/realign_suggested_classification.py --dry-run
  python /app/scripts/realign_suggested_classification.py --remap
  python /app/scripts/realign_suggested_classification.py --reclassify --limit 500 --stagger 2
  python /app/scripts/realign_suggested_classification.py --remap --reclassify --limit 2000
"""

from __future__ import annotations

import argparse
import sys

from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.models.activity import RawEmail
from app.models.business_object import BusinessObject
from app.models.enums import UniversalStatus
from app.services.realign_object_types import realign_object_types, realign_po_subjects


def _suggested_raw_ids(db, *, limit: int) -> list:
    """Suggested-band raw ids; PO-ish subjects first so mapping fixes land early."""
    settings = get_settings()
    auto = float(settings.ai_confidence_auto)
    suggest = float(settings.ai_confidence_suggest)
    from sqlalchemy import case, or_

    poish = or_(
        RawEmail.subject.ilike("%purchase order%"),
        RawEmail.subject.ilike("PO %"),
        RawEmail.subject.ilike("PO-%"),
        RawEmail.subject.ilike("% PO %"),
        RawEmail.subject.ilike("Fwd: PO%"),
        RawEmail.subject.ilike("Re: PO%"),
        BusinessObject.primary_category.in_(["PURCHASE_ORDER", "PURCHASE"]),
    )
    rows = db.execute(
        select(RawEmail.id)
        .join(BusinessObject, BusinessObject.id == RawEmail.object_id)
        .where(
            RawEmail.object_id.is_not(None),
            RawEmail.processing_state.notin_(["ignored"]),
            RawEmail.triage_state.in_(["pending", "needs_review"]),
            BusinessObject.status.notin_(
                [UniversalStatus.completed, UniversalStatus.cancelled]
            ),
            BusinessObject.ai_confidence.is_not(None),
            BusinessObject.ai_confidence >= suggest,
            BusinessObject.ai_confidence < auto,
        )
        .order_by(
            case((poish, 0), else_=1),
            RawEmail.received_at.desc().nullslast(),
        )
        .limit(limit)
    ).scalars().all()
    return list(rows)


def _suggested_object_ids(db, *, limit: int | None = None) -> list:
    settings = get_settings()
    auto = float(settings.ai_confidence_auto)
    suggest = float(settings.ai_confidence_suggest)
    q = (
        select(BusinessObject.id)
        .join(RawEmail, RawEmail.object_id == BusinessObject.id)
        .where(
            RawEmail.processing_state.notin_(["ignored"]),
            RawEmail.triage_state.in_(["pending", "needs_review"]),
            BusinessObject.status.notin_(
                [UniversalStatus.completed, UniversalStatus.cancelled]
            ),
            BusinessObject.ai_confidence.is_not(None),
            BusinessObject.ai_confidence >= suggest,
            BusinessObject.ai_confidence < auto,
            BusinessObject.primary_category.is_not(None),
        )
        .group_by(BusinessObject.id)
        .order_by(BusinessObject.id)
    )
    if limit is not None:
        q = q.limit(limit)
    return list(db.execute(q).scalars().all())


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--dry-run", action="store_true", help="Report only; no writes / no queue")
    p.add_argument("--remap", action="store_true", help="Realign object_type from primary_category")
    p.add_argument(
        "--remap-all",
        action="store_true",
        help="Remap all open objects (not only Suggested band)",
    )
    p.add_argument(
        "--po-subjects",
        action="store_true",
        help="Promote clear PO subjects to PURCHASE_ORDER / purchase_order",
    )
    p.add_argument(
        "--reclassify",
        action="store_true",
        help="Queue force_inplace classify for Suggested-band raw emails",
    )
    p.add_argument("--limit", type=int, default=2000, help="Max raw emails to reclassify")
    p.add_argument("--stagger", type=float, default=2.0, help="Seconds between Celery tasks")
    args = p.parse_args()

    if (
        not args.remap
        and not args.remap_all
        and not args.po_subjects
        and not args.reclassify
        and not args.dry_run
    ):
        p.error(
            "Specify --dry-run and/or --remap/--remap-all/--po-subjects "
            "and/or --reclassify"
        )

    db = SessionLocal()
    try:
        if args.dry_run or args.remap or args.remap_all:
            object_ids = None if args.remap_all else _suggested_object_ids(db)
            report = realign_object_types(
                db,
                dry_run=args.dry_run or not (args.remap or args.remap_all),
                object_ids=object_ids,
            )
            scope = "all-open" if args.remap_all else "suggested-objects"
            print(
                f"[remap:{scope}] scanned={report['scanned']} "
                f"changed={report['changed']} skipped={report['skipped']} "
                f"dry_run={report['dry_run']}"
            )
            for s in report["samples"][:25]:
                print(
                    f"  {s['code']}: {s['from']} → {s['to']} "
                    f"(category={s['category']})"
                )

        if args.dry_run or args.po_subjects:
            object_ids = _suggested_object_ids(db)
            po_report = realign_po_subjects(
                db,
                dry_run=args.dry_run or not args.po_subjects,
                object_ids=object_ids,
            )
            print(
                f"[po-subjects:suggested] scanned={po_report['scanned']} "
                f"changed={po_report['changed']} skipped={po_report['skipped']} "
                f"dry_run={po_report['dry_run']}"
            )
            for s in po_report["samples"][:25]:
                print(
                    f"  {s['code']}: {s['from_cat']}/{s['from_type']} → {s['to']} "
                    f"| {s['subject']}"
                )

        if args.reclassify:
            ids = _suggested_raw_ids(db, limit=args.limit)
            print(f"[reclassify] suggested_raw_emails={len(ids)} limit={args.limit}")
            if args.dry_run:
                print("[reclassify] dry-run — not queued")
                return 0
            from workers.tasks.classify_extract import classify_extract

            for i, rid in enumerate(ids):
                # kwargs force=True survives Celery inspect/retry more clearly than positional.
                classify_extract.apply_async(
                    args=[str(rid)],
                    kwargs={"force": True},
                    countdown=max(0.0, i * float(args.stagger)),
                )
            print(
                f"[reclassify] queued={len(ids)} force_inplace "
                f"stagger={args.stagger}s"
            )
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
