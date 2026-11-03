"""Work List / keyword FTS via search_tsv."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.business_object import BusinessObject
from app.models.enums import ObjectType
from app.services.object_engine import create_business_object
from app.services.object_search import object_text_match


def test_object_text_match_hits_title_via_search_tsv(db_session: Session):
    obj = create_business_object(
        db_session,
        object_type=ObjectType.rfq,
        title="UniqueZebraCleaningSystem RFQ",
        next_action="Quote",
    )
    db_session.flush()
    rows = db_session.execute(
        select(BusinessObject).where(object_text_match("UniqueZebraCleaningSystem"))
    ).scalars().all()
    assert obj in rows


def test_object_text_match_hits_code_ilike(db_session: Session):
    obj = create_business_object(
        db_session,
        object_type=ObjectType.rfq,
        title="Plain title",
        next_action="Quote",
    )
    db_session.flush()
    rows = db_session.execute(
        select(BusinessObject).where(object_text_match(obj.code))
    ).scalars().all()
    assert obj in rows


def test_object_text_match_hits_uuid(db_session: Session):
    obj = create_business_object(
        db_session,
        object_type=ObjectType.rfq,
        title="UUID lookup",
        next_action="Quote",
    )
    db_session.flush()
    rows = db_session.execute(
        select(BusinessObject).where(object_text_match(str(obj.id)))
    ).scalars().all()
    assert obj in rows


def test_comma_separated_codes_via_workspace_filter(db_session: Session):
    from app.services.workspace_filters import (
        apply_to_business_object_query,
        parse_workspace_filters,
    )

    a = create_business_object(
        db_session, object_type=ObjectType.rfq, title="A", next_action="x"
    )
    b = create_business_object(
        db_session, object_type=ObjectType.rfq, title="B", next_action="y"
    )
    other = create_business_object(
        db_session, object_type=ObjectType.rfq, title="C", next_action="z"
    )
    db_session.flush()

    filters = parse_workspace_filters(keyword=f"{a.code}, {b.code}")
    q = apply_to_business_object_query(select(BusinessObject), filters)
    rows = db_session.execute(q).scalars().all()
    codes = {r.code for r in rows}
    assert a.code in codes
    assert b.code in codes
    assert other.code not in codes
