"""Full schema migration from docs/05 including cross-mailbox de-dupe tables."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0002_full_schema"
down_revision = "0001_empty"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute('CREATE EXTENSION IF NOT EXISTS "pgcrypto"')
    op.execute('CREATE EXTENSION IF NOT EXISTS "vector"')
    op.execute('CREATE EXTENSION IF NOT EXISTS "pg_trgm"')

    # Create enums via SQLAlchemy metadata
    from app.core.db import Base
    import app.models  # noqa: F401

    bind = op.get_bind()
    Base.metadata.create_all(bind=bind)

    # pgvector embedding column
    op.execute(
        """
        ALTER TABLE object_embedding
        ADD COLUMN IF NOT EXISTS embedding vector(1536)
        """
    )
    # Useful indexes from docs/05
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_org_legal_name_trgm ON organization USING gin (legal_name gin_trgm_ops)"
    )
    op.execute("CREATE INDEX IF NOT EXISTS idx_org_email_domains ON organization USING gin (email_domains)")
    op.execute("CREATE INDEX IF NOT EXISTS idx_contact_email ON contact USING gin (email_addresses)")
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_contact_name_trgm ON contact USING gin (full_name gin_trgm_ops)"
    )
    op.execute("CREATE INDEX IF NOT EXISTS idx_bo_type ON business_object(object_type)")
    op.execute("CREATE INDEX IF NOT EXISTS idx_bo_status ON business_object(status)")
    op.execute("CREATE INDEX IF NOT EXISTS idx_bo_owner ON business_object(owner_id)")
    op.execute("CREATE INDEX IF NOT EXISTS idx_bo_due ON business_object(due_at)")
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_bo_unowned ON business_object(id) "
        "WHERE owner_id IS NULL AND status NOT IN ('completed','cancelled')"
    )
    op.execute(
        """
        ALTER TABLE business_object ADD COLUMN IF NOT EXISTS search_tsv tsvector
        GENERATED ALWAYS AS (
          to_tsvector('simple',
            coalesce(title,'') || ' ' || coalesce(description,'') || ' ' || coalesce(ai_summary,''))
        ) STORED
        """
    )
    op.execute("CREATE INDEX IF NOT EXISTS idx_bo_search ON business_object USING gin (search_tsv)")
    op.execute("CREATE INDEX IF NOT EXISTS idx_activity_object ON activity(object_id, occurred_at DESC)")
    op.execute("CREATE INDEX IF NOT EXISTS idx_raw_email_state ON raw_email(processing_state)")
    op.execute("CREATE INDEX IF NOT EXISTS idx_raw_email_triage ON raw_email(triage_state)")

    # FK for classification_feedback.raw_email_id
    op.execute(
        """
        ALTER TABLE classification_feedback
        DROP CONSTRAINT IF EXISTS fk_feedback_raw_email;
        ALTER TABLE classification_feedback
        ADD CONSTRAINT fk_feedback_raw_email
        FOREIGN KEY (raw_email_id) REFERENCES raw_email(id) ON DELETE SET NULL
        """
    )


def downgrade() -> None:
    from app.core.db import Base
    import app.models  # noqa: F401

    bind = op.get_bind()
    Base.metadata.drop_all(bind=bind)
