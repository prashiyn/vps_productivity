"""Denormalize primary_category + summary_family on business_object (docs/10 §9)."""

revision = "0008_primary_category"
down_revision = "0007_assignee_show_in_picker"
branch_labels = None
depends_on = None

from alembic import op
import sqlalchemy as sa

from app.migration_idempotent import add_column_if_missing, create_index_if_missing


def upgrade() -> None:
    add_column_if_missing(
        "business_object", sa.Column("primary_category", sa.Text(), nullable=True)
    )
    add_column_if_missing(
        "business_object", sa.Column("summary_family", sa.Text(), nullable=True)
    )
    create_index_if_missing(
        "idx_bo_primary_category", "business_object", ["primary_category"]
    )

    # First classifier label chronologically, then manual overrides win.
    op.execute(
        """
        WITH first_cat AS (
          SELECT DISTINCT ON (a.object_id)
            a.object_id,
            a.ai_interpretation->'classification'->>'primary_category' AS cat,
            a.ai_interpretation->'classification'->>'source' AS src,
            a.occurred_at
          FROM activity a
          WHERE a.object_id IS NOT NULL
            AND a.ai_interpretation IS NOT NULL
            AND (a.ai_interpretation->'classification'->>'primary_category') IS NOT NULL
            AND (a.ai_interpretation->'classification'->>'primary_category') <> 'FOLLOW_UP'
          ORDER BY a.object_id, a.occurred_at ASC NULLS LAST
        ),
        manual_cat AS (
          SELECT DISTINCT ON (a.object_id)
            a.object_id,
            a.ai_interpretation->'classification'->>'primary_category' AS cat
          FROM activity a
          WHERE a.object_id IS NOT NULL
            AND a.ai_interpretation->'classification'->>'source' = 'manual'
            AND (a.ai_interpretation->'classification'->>'primary_category') IS NOT NULL
            AND (a.ai_interpretation->'classification'->>'primary_category') <> 'FOLLOW_UP'
          ORDER BY a.object_id, a.occurred_at DESC NULLS LAST
        ),
        resolved AS (
          SELECT
            f.object_id,
            COALESCE(m.cat, f.cat) AS cat
          FROM first_cat f
          LEFT JOIN manual_cat m ON m.object_id = f.object_id
        )
        UPDATE business_object bo
        SET primary_category = r.cat,
            summary_family = CASE r.cat
              WHEN 'RFQ' THEN 'commercial_business'
              WHEN 'INQUIRY' THEN 'commercial_business'
              WHEN 'COMMERCIAL' THEN 'commercial_business'
              WHEN 'CUSTOMER_COMMUNICATION' THEN 'commercial_business'
              WHEN 'SERVICE_REQUEST' THEN 'service_complaints'
              WHEN 'COMPLAINT' THEN 'service_complaints'
              WHEN 'ENGINEERING' THEN 'engineering_project'
              WHEN 'PROJECT' THEN 'engineering_project'
              WHEN 'MEETING' THEN 'meeting_events'
              WHEN 'EVENT' THEN 'meeting_events'
              WHEN 'EXHIBITION' THEN 'meeting_events'
              WHEN 'SUPPLIER_QUOTATION' THEN 'supplier_procurement'
              WHEN 'SUPPLIER_COMMUNICATION' THEN 'supplier_procurement'
              WHEN 'PURCHASE' THEN 'supplier_procurement'
              WHEN 'PURCHASE_ORDER' THEN 'purchase_order'
              WHEN 'INVOICE' THEN 'finance_accounts'
              WHEN 'FINANCE_ACCOUNTS' THEN 'finance_accounts'
              WHEN 'INFORMATION' THEN 'information_internal'
              WHEN 'PUBLICATIONS' THEN 'information_internal'
              WHEN 'INTERNAL' THEN 'information_internal'
              WHEN 'DUBIOUS' THEN 'information_internal'
              WHEN 'PERSONAL' THEN 'personal_irrelevant_unknown'
              WHEN 'IRRELEVANT' THEN 'personal_irrelevant_unknown'
              WHEN 'IGNORE' THEN 'personal_irrelevant_unknown'
              WHEN 'UNKNOWN' THEN 'personal_irrelevant_unknown'
              ELSE NULL
            END
        FROM resolved r
        WHERE bo.id = r.object_id
        """
    )


def downgrade() -> None:
    op.drop_index("idx_bo_primary_category", table_name="business_object")
    op.drop_column("business_object", "summary_family")
    op.drop_column("business_object", "primary_category")
