"""Full-text search helpers over business_object.search_tsv (docs/05 / Slice 6)."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import ColumnElement, func, or_

from app.models.business_object import BusinessObject


def object_text_match(term: str) -> ColumnElement[bool]:
    """Match one search term via search_tsv, plus fields not covered by the GIN column.

    ``search_tsv`` indexes title + description + ai_summary. ``code`` (Work List ID),
    ``next_action``, and ``entity_name`` stay on ILIKE / equality so RFQ-… codes hit.
    UUID primary keys also match when the term is a valid UUID.
    """
    t = (term or "").strip()
    if not t:
        return BusinessObject.id.is_(None)  # never matches
    pat = f"%{t}%"
    fts = BusinessObject.search_tsv.op("@@")(func.plainto_tsquery("simple", t))
    clauses: list[ColumnElement[bool]] = [
        fts,
        func.lower(BusinessObject.code) == t.lower(),
        BusinessObject.code.ilike(pat),
        BusinessObject.next_action.ilike(pat),
        BusinessObject.entity_name.ilike(pat),
    ]
    try:
        clauses.append(BusinessObject.id == UUID(t))
    except ValueError:
        pass
    return or_(*clauses)
