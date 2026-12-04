"""Password hash on app_user for email/password login alongside Google."""

revision = "0015_app_user_password"
down_revision = "0014_search_indexes"
branch_labels = None
depends_on = None

from alembic import op
import sqlalchemy as sa

from app.migration_idempotent import add_column_if_missing


def upgrade() -> None:
    add_column_if_missing("app_user", sa.Column("password_hash", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("app_user", "password_hash")
