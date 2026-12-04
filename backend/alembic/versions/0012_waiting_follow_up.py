"""Phase 2: waiting_since and dated follow-up columns (docs/13)."""

revision = "0012_waiting_follow_up"
down_revision = "0011_classification_rule"
branch_labels = None
depends_on = None

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect
from sqlalchemy.dialects import postgresql

from app.migration_idempotent import (
    add_column_if_missing,
    create_index_if_missing,
    has_column,
)


def upgrade() -> None:
    add_column_if_missing(
        "business_object",
        sa.Column("waiting_since", sa.DateTime(timezone=True), nullable=True),
    )
    add_column_if_missing(
        "business_object",
        sa.Column("follow_up_at", sa.DateTime(timezone=True), nullable=True),
    )
    add_column_if_missing(
        "business_object",
        sa.Column("follow_up_note", sa.Text(), nullable=True),
    )
    add_column_if_missing(
        "business_object",
        sa.Column("follow_up_owner_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    fks = {fk["name"] for fk in inspect(op.get_bind()).get_foreign_keys("business_object")}
    if "fk_business_object_follow_up_owner" not in fks and has_column(
        "business_object", "follow_up_owner_id"
    ):
        op.create_foreign_key(
            "fk_business_object_follow_up_owner",
            "business_object",
            "app_user",
            ["follow_up_owner_id"],
            ["id"],
            ondelete="SET NULL",
        )
    create_index_if_missing(
        "ix_business_object_waiting_since", "business_object", ["waiting_since"]
    )
    create_index_if_missing(
        "ix_business_object_follow_up_at", "business_object", ["follow_up_at"]
    )
    op.execute(
        """
        UPDATE business_object
        SET waiting_since = COALESCE(updated_at, created_at, now())
        WHERE status IN ('waiting_internal', 'waiting_external')
          AND waiting_since IS NULL
        """
    )


def downgrade() -> None:
    op.drop_index("ix_business_object_follow_up_at", table_name="business_object")
    op.drop_index("ix_business_object_waiting_since", table_name="business_object")
    op.drop_constraint("fk_business_object_follow_up_owner", "business_object", type_="foreignkey")
    op.drop_column("business_object", "follow_up_owner_id")
    op.drop_column("business_object", "follow_up_note")
    op.drop_column("business_object", "follow_up_at")
    op.drop_column("business_object", "waiting_since")
