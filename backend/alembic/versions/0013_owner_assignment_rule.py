"""Default owner by classifier category (docs/06 route step)."""

revision = "0013_owner_assignment_rule"
down_revision = "0012_waiting_follow_up"
branch_labels = None
depends_on = None

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from app.migration_idempotent import create_index_if_missing, has_table


def upgrade() -> None:
    if not has_table("owner_assignment_rule"):
        op.create_table(
            "owner_assignment_rule",
            sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column("name", sa.Text(), nullable=False),
            sa.Column("match_category", sa.Text(), nullable=False),
            sa.Column("set_owner_id", postgresql.UUID(as_uuid=True), nullable=True),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                server_default=sa.func.now(),
                nullable=False,
            ),
            sa.ForeignKeyConstraint(["set_owner_id"], ["assignee.id"], ondelete="SET NULL"),
        )
    create_index_if_missing(
        "idx_owner_assignment_rule_active_cat",
        "owner_assignment_rule",
        ["is_active", "match_category"],
    )


def downgrade() -> None:
    op.drop_index("idx_owner_assignment_rule_active_cat", table_name="owner_assignment_rule")
    op.drop_table("owner_assignment_rule")
