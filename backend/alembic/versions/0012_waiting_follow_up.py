"""Phase 2: waiting_since and dated follow-up columns (docs/13)."""

revision = "0012_waiting_follow_up"
down_revision = "0011_classification_rule"
branch_labels = None
depends_on = None

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


def upgrade() -> None:
    op.add_column(
        "business_object",
        sa.Column("waiting_since", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "business_object",
        sa.Column("follow_up_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "business_object",
        sa.Column("follow_up_note", sa.Text(), nullable=True),
    )
    op.add_column(
        "business_object",
        sa.Column("follow_up_owner_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_business_object_follow_up_owner",
        "business_object",
        "app_user",
        ["follow_up_owner_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_business_object_waiting_since", "business_object", ["waiting_since"])
    op.create_index("ix_business_object_follow_up_at", "business_object", ["follow_up_at"])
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
