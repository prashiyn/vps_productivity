#!/usr/bin/env python3
"""Purge assignees/users leaked by unit tests into the shared database.

Matches:
  - u-<uuid>@example.com / owner- / other- (legacy leak pattern)
  - *@wct-test.invalid (current test marker domain)

Also removes business objects created during those tests when clearly identifiable
(titles used by enrichment/object-engine tests) and orphan activities.
"""

from __future__ import annotations

import re
import sys

from sqlalchemy import create_engine, delete, select
from sqlalchemy.orm import sessionmaker

from app.core.config import get_settings
from app.models.activity import Activity, AuditLog, Commitment, Document
from app.models.assignee import Assignee
from app.models.business_object import BusinessObject
from app.models.details import (
    EventDetails,
    InformationDetails,
    MeetingDetails,
    RfqDetails,
    ServiceDetails,
    SupplierQuoteDetails,
    TaskDetails,
)
from app.models.identity import AppUser

_LEGACY = re.compile(
    r"^(u|owner|other)-[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}@example\.com$",
    re.I,
)
_TEST_DOMAIN = "wct-test.invalid"
_TEST_TITLES = {
    "Enrich me",
    "Confirm enrich",
    "Skip enrich",
    "Docs",
    "Test RFQ cleaning system",
}


def _is_test_email(email: str) -> bool:
    e = (email or "").strip().lower()
    if e.endswith(f"@{_TEST_DOMAIN}"):
        return True
    return bool(_LEGACY.match(e))


def main() -> int:
    settings = get_settings()
    url = settings.database_url
    if not url:
        print("No database URL configured", file=sys.stderr)
        return 1
    if url.startswith("postgresql://"):
        url = url.replace("postgresql://", "postgresql+psycopg://", 1)

    engine = create_engine(url)
    Session = sessionmaker(bind=engine)
    db = Session()
    try:
        assignees = list(db.execute(select(Assignee)).scalars().all())
        users = list(db.execute(select(AppUser)).scalars().all())
        test_assignees = [a for a in assignees if _is_test_email(a.email)]
        test_users = [u for u in users if _is_test_email(u.email)]
        assignee_ids = {a.id for a in test_assignees}
        user_ids = {u.id for u in test_users}

        print(f"Found {len(test_assignees)} test assignees, {len(test_users)} test app_users")

        obj_ids: set = set()
        if _TEST_TITLES:
            for o in db.execute(
                select(BusinessObject).where(BusinessObject.title.in_(_TEST_TITLES))
            ).scalars():
                obj_ids.add(o.id)
        if assignee_ids:
            for o in db.execute(
                select(BusinessObject).where(BusinessObject.owner_id.in_(assignee_ids))
            ).scalars():
                obj_ids.add(o.id)
        if user_ids:
            for oid in db.execute(
                select(Activity.object_id).where(Activity.user_id.in_(user_ids)).distinct()
            ).scalars():
                if oid:
                    obj_ids.add(oid)
            for o in db.execute(
                select(BusinessObject).where(BusinessObject.next_action_owner_id.in_(user_ids))
            ).scalars():
                obj_ids.add(o.id)
        print(f"Found {len(obj_ids)} related business objects to remove")

        if obj_ids:
            for model in (
                Commitment,
                Document,
                Activity,
                RfqDetails,
                ServiceDetails,
                SupplierQuoteDetails,
                MeetingDetails,
                EventDetails,
                InformationDetails,
                TaskDetails,
            ):
                db.execute(delete(model).where(model.object_id.in_(obj_ids)))
            db.execute(delete(AuditLog).where(AuditLog.entity_id.in_(obj_ids)))
            # Child tasks may reference parent; delete BOs
            db.execute(delete(BusinessObject).where(BusinessObject.id.in_(obj_ids)))

        # Activities left on non-deleted objects that reference test users
        if user_ids:
            db.execute(delete(Activity).where(Activity.user_id.in_(user_ids)))
            db.execute(delete(AuditLog).where(AuditLog.changed_by.in_(user_ids)))

        if assignee_ids:
            db.execute(delete(Assignee).where(Assignee.id.in_(assignee_ids)))
        if user_ids:
            db.execute(delete(AppUser).where(AppUser.id.in_(user_ids)))

        db.commit()
        print(
            f"Purged: assignees={len(assignee_ids)} users={len(user_ids)} objects={len(obj_ids)}"
        )
        return 0
    except Exception as exc:
        db.rollback()
        print(f"Purge failed: {exc}", file=sys.stderr)
        return 1
    finally:
        db.close()
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
