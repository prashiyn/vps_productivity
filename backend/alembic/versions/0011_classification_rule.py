"""Admin classification nudge rules: Suggested → Pre-confirmed."""

revision = "0011_classification_rule"
down_revision = "0010_remap_stale_engine_types"
branch_labels = None
depends_on = None

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from app.migration_idempotent import create_index_if_missing, has_table


def upgrade() -> None:
    if not has_table("classification_rule"):
        op.create_table(
            "classification_rule",
            sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column("name", sa.Text(), nullable=False),
            sa.Column("match_category", sa.Text(), nullable=False),
            sa.Column("match_mailbox", sa.Text(), nullable=True),
            sa.Column(
                "min_confidence",
                sa.Numeric(4, 3),
                nullable=False,
                server_default=sa.text("0.800"),
            ),
            sa.Column(
                "promote_to",
                sa.Text(),
                nullable=False,
                server_default=sa.text("'pre_confirmed'"),
            ),
            sa.Column(
                "is_active",
                sa.Boolean(),
                nullable=False,
                server_default=sa.text("true"),
            ),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                server_default=sa.text("now()"),
                nullable=False,
            ),
        )
    create_index_if_missing(
        "idx_classification_rule_active_cat",
        "classification_rule",
        ["is_active", "match_category"],
    )


def downgrade() -> None:
    op.drop_index("idx_classification_rule_active_cat", table_name="classification_rule")
    op.drop_table("classification_rule")
