"""Assignees for ownership (mailbox + Admin-managed). Separates login users from owners."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from app.migration_idempotent import create_index_if_missing, has_table

revision = "0004_assignees"
down_revision = "0003_classification_intelligence"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 0002 create_all may already have assignee + FKs from current models.
    if not has_table("assignee"):
        op.create_table(
            "assignee",
            sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column("name", sa.Text(), nullable=False),
            sa.Column("email", sa.Text(), nullable=False),
            sa.Column("source", sa.Text(), nullable=False, server_default="manual"),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
            sa.UniqueConstraint("email", name="uq_assignee_email"),
        )
        create_index_if_missing("idx_assignee_active", "assignee", ["is_active"])

        # Clear any legacy owner refs (app_user) before retargeting FK.
        op.execute("UPDATE business_object SET owner_id = NULL WHERE owner_id IS NOT NULL")
        op.execute("UPDATE routing_rule SET set_owner_id = NULL WHERE set_owner_id IS NOT NULL")

        op.drop_constraint("business_object_owner_id_fkey", "business_object", type_="foreignkey")
        op.create_foreign_key(
            "business_object_owner_id_fkey",
            "business_object",
            "assignee",
            ["owner_id"],
            ["id"],
            ondelete="SET NULL",
        )

        op.drop_constraint("routing_rule_set_owner_id_fkey", "routing_rule", type_="foreignkey")
        op.create_foreign_key(
            "routing_rule_set_owner_id_fkey",
            "routing_rule",
            "assignee",
            ["set_owner_id"],
            ["id"],
            ondelete="SET NULL",
        )
    else:
        create_index_if_missing("idx_assignee_active", "assignee", ["is_active"])


def downgrade() -> None:
    op.execute("UPDATE business_object SET owner_id = NULL WHERE owner_id IS NOT NULL")
    op.execute("UPDATE routing_rule SET set_owner_id = NULL WHERE set_owner_id IS NOT NULL")

    op.drop_constraint("business_object_owner_id_fkey", "business_object", type_="foreignkey")
    op.create_foreign_key(
        "business_object_owner_id_fkey",
        "business_object",
        "app_user",
        ["owner_id"],
        ["id"],
        ondelete="SET NULL",
    )

    op.drop_constraint("routing_rule_set_owner_id_fkey", "routing_rule", type_="foreignkey")
    op.create_foreign_key(
        "routing_rule_set_owner_id_fkey",
        "routing_rule",
        "app_user",
        ["set_owner_id"],
        ["id"],
    )

    op.drop_index("idx_assignee_active", table_name="assignee")
    op.drop_table("assignee")
