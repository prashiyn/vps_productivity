"""Assignee show_in_picker — hide shared mailboxes from owner droplists."""

revision = "0007_assignee_show_in_picker"
down_revision = "0006_app_setting"
branch_labels = None
depends_on = None

from alembic import op
import sqlalchemy as sa

from app.migration_idempotent import add_column_if_missing, create_index_if_missing


def upgrade() -> None:
    add_column_if_missing(
        "assignee",
        sa.Column(
            "show_in_picker",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("true"),
        ),
    )
    create_index_if_missing(
        "idx_assignee_picker", "assignee", ["is_active", "show_in_picker"]
    )
    # Shared/generic mailbox — keep for ingest, hide from owner droplists.
    op.execute(
        """
        UPDATE assignee
        SET show_in_picker = false
        WHERE lower(email) = 'sales@vpstechnics.in'
        """
    )


def downgrade() -> None:
    op.drop_index("idx_assignee_picker", table_name="assignee")
    op.drop_column("assignee", "show_in_picker")
