#!/usr/bin/env python3
"""Run Slice 11 acceptance report (docs/02 §9) against the current DB.

Usage (in backend container):
  python /app/scripts/run_acceptance.py
  python /app/scripts/run_acceptance.py --backfill-next-actions
"""

from __future__ import annotations

import argparse
import json
import sys

from app.core.db import SessionLocal
from app.services.acceptance import run_acceptance_report


def main() -> int:
    parser = argparse.ArgumentParser(description="WCT MVP acceptance harness")
    parser.add_argument(
        "--backfill-next-actions",
        action="store_true",
        help="Fill missing next_action with type defaults before measuring",
    )
    parser.add_argument("--json", action="store_true", help="Print full JSON report")
    args = parser.parse_args()

    db = SessionLocal()
    try:
        report = run_acceptance_report(
            db, backfill_next_actions=args.backfill_next_actions
        )
        if args.backfill_next_actions and report.get("backfilled_next_actions"):
            db.commit()
        if args.json:
            print(json.dumps(report, indent=2, default=str))
        else:
            print(f"checked_at: {report['checked_at']}")
            print(f"all_passed: {report['all_passed']}")
            print(
                f"passed={report['passed_count']} failed={report['failed_count']} "
                f"undecided={report['undecided_count']}"
            )
            if report.get("backfilled_next_actions"):
                print(f"backfilled_next_actions: {report['backfilled_next_actions']}")
            print("thresholds:", json.dumps(report["thresholds"]))
            for c in report["criteria"]:
                status = {True: "PASS", False: "FAIL", None: "N/A"}.get(c["passed"], "?")
                print(
                    f"  [{status}] #{c['id']} {c['name']}: actual={c['actual']} "
                    f"target={c['target']}"
                )
        return 0 if report["all_passed"] else 1
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
