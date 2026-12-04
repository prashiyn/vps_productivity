"""Promote purchase_order / purchase / finance_accounts / engineering engine types.

Matches CATEGORY_TO_OBJECT_TYPE after category-first remapping out of information.
"""

revision = "0009_engine_types_promote"
down_revision = "0008_primary_category"
branch_labels = None
depends_on = None

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from app.migration_idempotent import has_table


_NEW_TYPES = (
    "purchase_order",
    "purchase",
    "finance_accounts",
    "engineering",
)

# primary_category → new object_type (COMMERCIAL → finance_accounts per map)
_REMAP = (
    ("PURCHASE_ORDER", "purchase_order", "purchase_order_details"),
    ("PURCHASE", "purchase", "purchase_details"),
    ("INVOICE", "finance_accounts", "finance_accounts_details"),
    ("FINANCE_ACCOUNTS", "finance_accounts", "finance_accounts_details"),
    ("COMMERCIAL", "finance_accounts", "finance_accounts_details"),
    ("ENGINEERING", "engineering", "engineering_details"),
    ("PROJECT", "engineering", "engineering_details"),
)


def upgrade() -> None:
    # New enum values must be committed before they can be used (Postgres).
    with op.get_context().autocommit_block():
        for value in _NEW_TYPES:
            op.execute(sa.text(f"ALTER TYPE object_type ADD VALUE IF NOT EXISTS '{value}'"))

    if not has_table("purchase_order_details"):
        op.create_table(
            "purchase_order_details",
            sa.Column("object_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("business_object.id", ondelete="CASCADE"), primary_key=True),
            sa.Column("po_numbers", postgresql.JSONB(), server_default=sa.text("'[]'::jsonb")),
            sa.Column("po_direction", sa.Text()),
            sa.Column("po_value", sa.Numeric(16, 2)),
            sa.Column("currency", sa.Text()),
            sa.Column("delivery_date", sa.Date()),
            sa.Column("product_or_service", sa.Text()),
        )
    if not has_table("purchase_details"):
        op.create_table(
            "purchase_details",
            sa.Column("object_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("business_object.id", ondelete="CASCADE"), primary_key=True),
            sa.Column("item_or_service", sa.Text()),
            sa.Column("procurement_stage", sa.Text()),
            sa.Column("estimated_value", sa.Numeric(16, 2)),
            sa.Column("currency", sa.Text()),
        )
    if not has_table("finance_accounts_details"):
        op.create_table(
            "finance_accounts_details",
            sa.Column("object_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("business_object.id", ondelete="CASCADE"), primary_key=True),
            sa.Column("document_kind", sa.Text()),
            sa.Column("document_number", sa.Text()),
            sa.Column("amount", sa.Numeric(16, 2)),
            sa.Column("currency", sa.Text()),
            sa.Column("due_date", sa.Date()),
            sa.Column("party_role", sa.Text()),
        )
    if not has_table("engineering_details"):
        op.create_table(
            "engineering_details",
            sa.Column("object_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("business_object.id", ondelete="CASCADE"), primary_key=True),
            sa.Column("topic", sa.Text()),
            sa.Column("project_name", sa.Text()),
            sa.Column("work_kind", sa.Text()),
        )

    for category, new_type, details_table in _REMAP:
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
        op.execute(
            sa.text(
                f"""
                INSERT INTO {details_table} (object_id)
                SELECT id FROM business_object
                WHERE object_type = '{new_type}'
                  AND NOT EXISTS (
                    SELECT 1 FROM {details_table} d WHERE d.object_id = business_object.id
                  )
                """
            )
        )


def downgrade() -> None:
    for _category, new_type, details_table in _REMAP:
        op.execute(
            sa.text(
                f"""
                UPDATE business_object
                SET object_type = 'information'
                WHERE object_type = '{new_type}'
                """
            )
        )
        op.execute(sa.text(f"DROP TABLE IF EXISTS {details_table}"))
