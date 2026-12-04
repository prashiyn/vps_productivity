"""Indexes for triage open-queue, email date, and unowned-by-category lookups."""

revision = "0014_search_indexes"
down_revision = "0013_owner_assignment_rule"
branch_labels = None
depends_on = None

from alembic import op


def upgrade() -> None:
    op.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_raw_email_object_received
        ON raw_email (object_id, received_at)
        WHERE object_id IS NOT NULL
        """
    )
    op.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_raw_email_received_object
        ON raw_email (received_at, object_id)
        WHERE received_at IS NOT NULL AND object_id IS NOT NULL
        """
    )
    op.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_raw_email_open_received
        ON raw_email (received_at DESC NULLS LAST)
        WHERE triage_state IN ('pending'::triage_state, 'needs_review'::triage_state)
          AND processing_state <> 'ignored'
        """
    )
    op.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_bo_unowned_category
        ON business_object (primary_category)
        WHERE owner_id IS NULL
        """
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS idx_bo_unowned_category")
    op.execute("DROP INDEX IF EXISTS idx_raw_email_open_received")
    op.execute("DROP INDEX IF EXISTS idx_raw_email_received_object")
    op.execute("DROP INDEX IF EXISTS idx_raw_email_object_received")
