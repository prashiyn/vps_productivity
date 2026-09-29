"""Add classification intelligence columns to business_object (docs/08)."""

from alembic import op
import sqlalchemy as sa

revision = "0003_classification_intelligence"
down_revision = "0002_full_schema"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("business_object", sa.Column("business_intent", sa.Text(), nullable=True))
    op.add_column(
        "business_object",
        sa.Column("action_required", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    op.add_column("business_object", sa.Column("urgency", sa.Text(), nullable=True))
    op.add_column("business_object", sa.Column("classification_deadline", sa.Date(), nullable=True))
    op.add_column("business_object", sa.Column("customer_or_supplier", sa.Text(), nullable=True))
    op.add_column("business_object", sa.Column("entity_name", sa.Text(), nullable=True))
    op.add_column("business_object", sa.Column("classifier_version", sa.Text(), nullable=True))
    op.add_column(
        "business_object",
        sa.Column("classified_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("idx_bo_business_intent", "business_object", ["business_intent"])
    op.create_index("idx_bo_urgency", "business_object", ["urgency"])
    op.create_index("idx_bo_action_required", "business_object", ["action_required"])


def downgrade() -> None:
    op.drop_index("idx_bo_action_required", table_name="business_object")
    op.drop_index("idx_bo_urgency", table_name="business_object")
    op.drop_index("idx_bo_business_intent", table_name="business_object")
    op.drop_column("business_object", "classified_at")
    op.drop_column("business_object", "classifier_version")
    op.drop_column("business_object", "entity_name")
    op.drop_column("business_object", "customer_or_supplier")
    op.drop_column("business_object", "classification_deadline")
    op.drop_column("business_object", "urgency")
    op.drop_column("business_object", "action_required")
    op.drop_column("business_object", "business_intent")
