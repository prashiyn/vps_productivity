"""Remap stale information objects whose primary_category already maps elsewhere.

Historical INF-* rows labelled RFQ / SERVICE_REQUEST / etc. kept object_type=
information; align engine type to CATEGORY_TO_OBJECT_TYPE and ensure details rows.
"""

revision = "0010_remap_stale_engine_types"
down_revision = "0009_engine_types_promote"
branch_labels = None
depends_on = None

from alembic import op
import sqlalchemy as sa

# category → (object_type, insert_sql_for_missing_details)
_REMAP_UPDATES = (
    ("RFQ", "rfq"),
    ("INQUIRY", "rfq"),
    ("SERVICE_REQUEST", "service_request"),
    ("COMPLAINT", "service_request"),
    ("SUPPLIER_QUOTATION", "supplier_quote"),
    ("MEETING", "meeting"),
    ("EVENT", "event"),
    ("EXHIBITION", "event"),
)

_DETAIL_INSERTS = (
    (
        "rfq",
        """
        INSERT INTO rfq_details (object_id, missing_information)
        SELECT id, '[]'::jsonb FROM business_object bo
        WHERE bo.object_type = 'rfq'
          AND NOT EXISTS (SELECT 1 FROM rfq_details d WHERE d.object_id = bo.id)
        """,
    ),
    (
        "service_request",
        """
        INSERT INTO service_details (object_id, parts_required, site_visit_required)
        SELECT id, '[]'::jsonb, false FROM business_object bo
        WHERE bo.object_type = 'service_request'
          AND NOT EXISTS (SELECT 1 FROM service_details d WHERE d.object_id = bo.id)
        """,
    ),
    (
        "supplier_quote",
        """
        INSERT INTO supplier_quote_details (object_id)
        SELECT id FROM business_object bo
        WHERE bo.object_type = 'supplier_quote'
          AND NOT EXISTS (SELECT 1 FROM supplier_quote_details d WHERE d.object_id = bo.id)
        """,
    ),
    (
        "meeting",
        """
        INSERT INTO meeting_details (object_id, participants, decisions)
        SELECT id, '[]'::jsonb, '[]'::jsonb FROM business_object bo
        WHERE bo.object_type = 'meeting'
          AND NOT EXISTS (SELECT 1 FROM meeting_details d WHERE d.object_id = bo.id)
        """,
    ),
    (
        "event",
        """
        INSERT INTO event_details (object_id, attending_users, expected_leads, follow_up_required)
        SELECT id, '[]'::jsonb, '[]'::jsonb, false FROM business_object bo
        WHERE bo.object_type = 'event'
          AND NOT EXISTS (SELECT 1 FROM event_details d WHERE d.object_id = bo.id)
        """,
    ),
)


def upgrade() -> None:
    for category, new_type in _REMAP_UPDATES:
        op.execute(
            sa.text(
                f"""
                UPDATE business_object
                SET object_type = '{new_type}'
                WHERE object_type = 'information'
                  AND primary_category = '{category}'
                """
            )
        )
    for _otype, insert_sql in _DETAIL_INSERTS:
        op.execute(sa.text(insert_sql))


def downgrade() -> None:
    pass
