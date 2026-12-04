"""Unit tests for workspace keyword DSL."""

from app.services.workspace_filters import parse_keyword_dsl, parse_workspace_filters


def test_keyword_or():
    assert parse_keyword_dsl("titan | jewelry") == [["titan"], ["jewelry"]]


def test_keyword_comma_or_codes():
    assert parse_keyword_dsl("RFQ-2026-00001, RFQ-2026-00002") == [
        ["RFQ-2026-00001"],
        ["RFQ-2026-00002"],
    ]
    assert parse_keyword_dsl("RFQ-2026-00001,RFQ-2026-00002,SRV-2026-00003") == [
        ["RFQ-2026-00001"],
        ["RFQ-2026-00002"],
        ["SRV-2026-00003"],
    ]


def test_keyword_and():
    assert parse_keyword_dsl("titan + jewelry") == [["titan", "jewelry"]]


def test_keyword_mixed():
    assert parse_keyword_dsl("titan + oven | jewelry") == [["titan", "oven"], ["jewelry"]]


def test_keyword_empty():
    assert parse_keyword_dsl(None) == []
    assert parse_keyword_dsl("  ") == []
    assert parse_keyword_dsl(" | + ") == []


def test_parse_mailboxes_csv_and_list():
    f = parse_workspace_filters(mailbox=["a@x.com,b@x.com", "c@x.com"])
    assert f.mailboxes == ["a@x.com", "b@x.com", "c@x.com"]


def test_parse_owner_and_due_scopes():
    f = parse_workspace_filters(owner="unassigned", due="overdue")
    assert f.owner == "unassigned"
    assert f.due == "overdue"
    assert f.active()
    bad = parse_workspace_filters(owner="everyone", due="tomorrow")
    assert bad.owner == "all"
    assert bad.due == "all"
    assert not bad.active()
    # Legacy "assigned" is ignored (use a specific owner id instead).
    assert parse_workspace_filters(owner="assigned").owner == "all"


def test_owner_and_due_predicates_on_business_objects(db_session):
    from datetime import datetime, timedelta, timezone

    from sqlalchemy import select

    from app.models.assignee import Assignee
    from app.models.enums import ObjectType
    from app.services.object_engine import create_business_object
    from app.services.workspace_filters import apply_to_business_object_query, parse_workspace_filters

    owner = Assignee(
        name="desk", email="desk@owner-due.test", source="manual", is_active=True
    )
    other = Assignee(
        name="other", email="other@owner-due.test", source="manual", is_active=True
    )
    db_session.add_all([owner, other])
    db_session.flush()
    now = datetime(2026, 11, 3, 12, 0, tzinfo=timezone.utc)
    unowned = create_business_object(
        db_session, object_type=ObjectType.rfq, title="No owner", next_action="Triage"
    )
    assigned = create_business_object(
        db_session,
        object_type=ObjectType.rfq,
        title="Owned",
        next_action="Quote",
        owner_id=owner.id,
    )
    overdue = create_business_object(
        db_session,
        object_type=ObjectType.rfq,
        title="Late",
        next_action="Chase",
        owner_id=owner.id,
        due_at=now - timedelta(days=1),
    )
    dated = create_business_object(
        db_session,
        object_type=ObjectType.rfq,
        title="Dated",
        next_action="Wait",
        owner_id=other.id,
        due_at=now + timedelta(days=3),
    )
    db_session.flush()

    from app.models.business_object import BusinessObject

    def ids(owner_scope: str, due_scope: str) -> set:
        ws = parse_workspace_filters(owner=owner_scope, due=due_scope)
        q = apply_to_business_object_query(select(BusinessObject), ws, now=now)
        return {r.id for r in db_session.execute(q).scalars().all()} & {
            unowned.id,
            assigned.id,
            overdue.id,
            dated.id,
        }

    assert ids("unassigned", "all") == {unowned.id}
    assert ids(str(owner.id), "all") == {assigned.id, overdue.id}
    assert ids(str(other.id), "all") == {dated.id}
    assert ids("all", "unset") == {unowned.id, assigned.id}
    assert ids("all", "set") == {overdue.id, dated.id}
    assert ids("all", "overdue") == {overdue.id}
    assert ids(str(owner.id), "overdue") == {overdue.id}
