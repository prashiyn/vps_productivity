#!/usr/bin/env python3
"""Repopulate Admin metadata recovered after DB wipe (idempotent).

Seeds:
  - app_user prashanth.yn@vpstechnics.in as manager (full Admin access; admin ≡ manager)
  - Assignees needed for owner rules (+ sales hide-from-picker)
  - 8 classification rules (Suggested → Pre-confirmed at ≥0.80)
  - 3 owner-assignment rules (category → default owner)

Usage (from repo root, stack up):
  docker compose exec -T backend python /app/scripts/seed_admin_metadata.py
"""

from __future__ import annotations

import os
from decimal import Decimal

from sqlalchemy import func, select

from app.core.db import SessionLocal
from app.models.activity import ClassificationRule, OwnerAssignmentRule
from app.models.assignee import Assignee
from app.models.enums import UserRole
from app.models.identity import AppUser
from app.services.passwords import hash_password

DOMAIN = "vpstechnics.in"
MANAGER_EMAIL = f"prashanth.yn@{DOMAIN}"

# Assignees referenced by owner rules / prior Admin setup.
ASSIGNEES: list[dict] = [
    {
        "email": f"accounts@{DOMAIN}",
        "name": "accounts",
        "source": "mailbox",
        "show_in_picker": True,
    },
    {
        "email": f"somashekhar@{DOMAIN}",
        "name": "somashekhar",
        "source": "mailbox",
        "show_in_picker": True,
    },
    {
        "email": f"purchase@{DOMAIN}",
        "name": "Purchase",
        "source": "mailbox",
        "show_in_picker": True,
    },
    {
        "email": f"sales@{DOMAIN}",
        "name": "Sales",
        "source": "manual",
        "show_in_picker": False,  # shared mailbox — keep for ingest, hide from droplists
    },
    {
        "email": f"aithal@{DOMAIN}",
        "name": "Aithal",
        "source": "manual",
        "show_in_picker": True,
    },
    {
        "email": MANAGER_EMAIL,
        "name": "prashanth.yn",
        "source": "mailbox",
        "show_in_picker": True,
    },
]

CLASSIFICATION_RULES: list[dict] = [
    {
        "name": "Accounts finance > 80%",
        "match_category": "FINANCE_ACCOUNTS",
        "match_mailbox": f"accounts@{DOMAIN}",
    },
    {
        "name": "PO in accounts > 80%",
        "match_category": "PURCHASE_ORDER",
        "match_mailbox": f"accounts@{DOMAIN}",
    },
    {
        "name": "Service > 80%",
        "match_category": "SERVICE_REQUEST",
        "match_mailbox": f"service@{DOMAIN}",
    },
    {
        "name": "Invoice > 80%",
        "match_category": "INVOICE",
        "match_mailbox": f"accounts@{DOMAIN}",
    },
    {
        "name": "Commercial > 80%",
        "match_category": "COMMERCIAL",
        "match_mailbox": f"accounts@{DOMAIN}",
    },
    {
        "name": "Engineering > 80%",
        "match_category": "ENGINEERING",
        "match_mailbox": f"somashekhar@{DOMAIN}",
    },
    {
        "name": "projects > 80%",
        "match_category": "PROJECT",
        "match_mailbox": f"somashekhar@{DOMAIN}",
    },
    {
        "name": "Purchase > 80%",
        "match_category": "PURCHASE",
        "match_mailbox": f"purchase@{DOMAIN}",
    },
]

# Rule names were not recovered from the old dump — use clear defaults.
OWNER_RULES: list[dict] = [
    {
        "name": "Finance / Accounts → accounts",
        "match_category": "FINANCE_ACCOUNTS",
        "owner_email": f"accounts@{DOMAIN}",
    },
    {
        "name": "Engineering → somashekhar",
        "match_category": "ENGINEERING",
        "owner_email": f"somashekhar@{DOMAIN}",
    },
    {
        "name": "Purchase → purchase",
        "match_category": "PURCHASE",
        "owner_email": f"purchase@{DOMAIN}",
    },
]


def _email_key(email: str) -> str:
    return (email or "").strip().lower()


def upsert_manager(db) -> AppUser:
    row = db.execute(
        select(AppUser).where(func.lower(AppUser.email) == _email_key(MANAGER_EMAIL))
    ).scalar_one_or_none()
    if row is None:
        row = AppUser(
            email=MANAGER_EMAIL,
            full_name="Prashanth YN",
            role=UserRole.manager,
            is_active=True,
        )
        db.add(row)
        print(f"+ app_user {MANAGER_EMAIL} role=manager")
    else:
        changed = []
        if row.role != UserRole.manager:
            row.role = UserRole.manager
            changed.append("role=manager")
        if not row.is_active:
            row.is_active = True
            changed.append("is_active=true")
        if changed:
            print(f"~ app_user {MANAGER_EMAIL} updated ({', '.join(changed)})")
        else:
            print(f"= app_user {MANAGER_EMAIL} already manager/active")

    # Password login uses email + ADMIN_PASSWORD from env (Google OAuth still works).
    admin_pw = (os.environ.get("ADMIN_PASSWORD") or "").strip()
    if not admin_pw:
        print("! ADMIN_PASSWORD not set in env — skipping password hash")
    else:
        try:
            row.password_hash = hash_password(admin_pw)
            print(f"~ app_user {MANAGER_EMAIL} password set from ADMIN_PASSWORD")
        except ValueError as exc:
            print(f"! ADMIN_PASSWORD rejected: {exc}")
    return row


def upsert_assignee(db, spec: dict) -> Assignee:
    email = spec["email"]
    row = db.execute(
        select(Assignee).where(func.lower(Assignee.email) == _email_key(email))
    ).scalar_one_or_none()
    if row is None:
        row = Assignee(
            email=email,
            name=spec["name"],
            source=spec["source"],
            is_active=True,
            show_in_picker=bool(spec["show_in_picker"]),
        )
        db.add(row)
        db.flush()
        print(f"+ assignee {email} name={spec['name']!r}")
        return row
    changed = []
    if row.name != spec["name"]:
        row.name = spec["name"]
        changed.append("name")
    if row.show_in_picker != bool(spec["show_in_picker"]):
        row.show_in_picker = bool(spec["show_in_picker"])
        changed.append("show_in_picker")
    if not row.is_active:
        row.is_active = True
        changed.append("is_active")
    if changed:
        print(f"~ assignee {email} updated ({', '.join(changed)})")
    else:
        print(f"= assignee {email}")
    return row


def upsert_classification_rule(db, spec: dict) -> None:
    row = db.execute(
        select(ClassificationRule).where(ClassificationRule.name == spec["name"])
    ).scalar_one_or_none()
    if row is None:
        db.add(
            ClassificationRule(
                name=spec["name"],
                match_category=spec["match_category"],
                match_mailbox=spec["match_mailbox"],
                min_confidence=Decimal("0.800"),
                promote_to="pre_confirmed",
                is_active=True,
            )
        )
        print(f"+ classification_rule {spec['name']!r}")
        return
    row.match_category = spec["match_category"]
    row.match_mailbox = spec["match_mailbox"]
    row.min_confidence = Decimal("0.800")
    row.promote_to = "pre_confirmed"
    row.is_active = True
    print(f"= classification_rule {spec['name']!r} refreshed")


def upsert_owner_rule(db, spec: dict, assignees_by_email: dict[str, Assignee]) -> None:
    owner = assignees_by_email[_email_key(spec["owner_email"])]
    row = db.execute(
        select(OwnerAssignmentRule).where(
            OwnerAssignmentRule.match_category == spec["match_category"]
        )
    ).scalar_one_or_none()
    if row is None:
        db.add(
            OwnerAssignmentRule(
                name=spec["name"],
                match_category=spec["match_category"],
                set_owner_id=owner.id,
                is_active=True,
            )
        )
        print(f"+ owner_assignment_rule {spec['match_category']} → {owner.email}")
        return
    row.name = spec["name"]
    row.set_owner_id = owner.id
    row.is_active = True
    print(f"= owner_assignment_rule {spec['match_category']} → {owner.email} refreshed")


def main() -> None:
    db = SessionLocal()
    try:
        upsert_manager(db)
        assignees_by_email: dict[str, Assignee] = {}
        for spec in ASSIGNEES:
            a = upsert_assignee(db, spec)
            assignees_by_email[_email_key(a.email)] = a
        db.flush()

        for spec in CLASSIFICATION_RULES:
            upsert_classification_rule(db, spec)

        for spec in OWNER_RULES:
            upsert_owner_rule(db, spec, assignees_by_email)

        db.commit()
        print("OK — admin metadata seeded")
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


if __name__ == "__main__":
    main()
