"""Operator labels: admin-managed manual categories and tags."""

revision = "0005_operator_labels"
down_revision = "0004_assignees"
branch_labels = None
depends_on = None

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from app.migration_idempotent import create_index_if_missing, has_table


def upgrade() -> None:
    if not has_table("operator_label"):
        op.create_table(
            "operator_label",
            sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column("kind", sa.Text(), nullable=False),
            sa.Column("key", sa.Text(), nullable=False),
            sa.Column("label", sa.Text(), nullable=False),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
            sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
            sa.Column(
                "config",
                postgresql.JSONB(astext_type=sa.Text()),
                nullable=False,
                server_default=sa.text("'{}'::jsonb"),
            ),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
            sa.UniqueConstraint("kind", "key", name="uq_operator_label_kind_key"),
        )
    create_index_if_missing(
        "idx_operator_label_kind_active", "operator_label", ["kind", "is_active"]
    )

    if not has_table("business_object_tag"):
        op.create_table(
            "business_object_tag",
            sa.Column(
                "object_id",
                postgresql.UUID(as_uuid=True),
                sa.ForeignKey("business_object.id", ondelete="CASCADE"),
                primary_key=True,
            ),
            sa.Column(
                "tag_id",
                postgresql.UUID(as_uuid=True),
                sa.ForeignKey("operator_label.id", ondelete="CASCADE"),
                primary_key=True,
            ),
            sa.Column(
                "created_by",
                postgresql.UUID(as_uuid=True),
                sa.ForeignKey("app_user.id", ondelete="SET NULL"),
                nullable=True,
            ),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
            sa.UniqueConstraint("object_id", "tag_id", name="uq_business_object_tag"),
        )
    create_index_if_missing("idx_business_object_tag_tag", "business_object_tag", ["tag_id"])

    # Seed defaults (stable UUIDs for idempotent re-runs are not required; gen_random_uuid).
    op.execute(
        """
        INSERT INTO operator_label (id, kind, key, label, is_active, sort_order, config)
        VALUES
          (gen_random_uuid(), 'tag', 'follow_up', 'Follow-up', true, 10, '{}'::jsonb),
          (gen_random_uuid(), 'tag', 'strategic', 'Strategic', true, 20, '{}'::jsonb),
          (gen_random_uuid(), 'tag', 'prospect', 'Prospect', true, 30, '{}'::jsonb),
          (gen_random_uuid(), 'category', 'IGNORE', 'Ignore', true, 100,
             '{"object_type": "information", "ignore": true}'::jsonb),
          (gen_random_uuid(), 'category', 'DUBIOUS', 'Dubious', true, 110,
             '{"object_type": "information", "ignore": false}'::jsonb)
        ON CONFLICT (kind, key) DO NOTHING
        """
    )

    # Best-effort: attach follow_up tag from legacy activity interpretations.
    op.execute(
        """
        INSERT INTO business_object_tag (object_id, tag_id, created_at)
        SELECT DISTINCT a.object_id, ol.id, now()
        FROM activity a
        CROSS JOIN operator_label ol
        WHERE ol.kind = 'tag' AND ol.key = 'follow_up'
          AND a.object_id IS NOT NULL
          AND a.ai_interpretation IS NOT NULL
          AND (
            (a.ai_interpretation->'tag_update'->>'follow_up') = 'true'
            OR (a.ai_interpretation->'classification'->>'is_follow_up') = 'true'
            OR (a.ai_interpretation->>'linked_as') = 'follow_up'
            OR (a.ai_interpretation->'classification'->>'primary_category') = 'FOLLOW_UP'
            OR (a.ai_interpretation->'tags') ? 'follow_up'
          )
        ON CONFLICT (object_id, tag_id) DO NOTHING
        """
    )


def downgrade() -> None:
    op.drop_index("idx_business_object_tag_tag", table_name="business_object_tag")
    op.drop_table("business_object_tag")
    op.drop_index("idx_operator_label_kind_active", table_name="operator_label")
    op.drop_table("operator_label")
