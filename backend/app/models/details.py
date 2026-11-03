import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Integer, Numeric, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models.enums import TaskStatus, task_status_enum


class RfqDetails(Base):
    __tablename__ = "rfq_details"

    object_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("business_object.id", ondelete="CASCADE"), primary_key=True
    )
    product_requested: Mapped[str | None] = mapped_column(Text)
    technical_requirements: Mapped[str | None] = mapped_column(Text)
    quotation_deadline: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    quotation_value: Mapped[Decimal | None] = mapped_column(Numeric(16, 2))
    quotation_sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    win_status: Mapped[str | None] = mapped_column(Text, default="open")
    missing_information: Mapped[list] = mapped_column(JSONB, default=list)


class ServiceDetails(Base):
    __tablename__ = "service_details"

    object_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("business_object.id", ondelete="CASCADE"), primary_key=True
    )
    machine: Mapped[str | None] = mapped_column(Text)
    serial_number: Mapped[str | None] = mapped_column(Text)
    problem_description: Mapped[str | None] = mapped_column(Text)
    reported_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    engineer_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("app_user.id"))
    promised_response_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    promised_resolution_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    parts_required: Mapped[list] = mapped_column(JSONB, default=list)
    site_visit_required: Mapped[bool] = mapped_column(Boolean, default=False)
    resolution_notes: Mapped[str | None] = mapped_column(Text)


class SupplierQuoteDetails(Base):
    __tablename__ = "supplier_quote_details"

    object_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("business_object.id", ondelete="CASCADE"), primary_key=True
    )
    item_or_service: Mapped[str | None] = mapped_column(Text)
    for_object_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("business_object.id", ondelete="SET NULL")
    )
    quoted_price: Mapped[Decimal | None] = mapped_column(Numeric(16, 2))
    lead_time_days: Mapped[int | None] = mapped_column(Integer)
    validity_until: Mapped[date | None] = mapped_column(Date)
    payment_terms: Mapped[str | None] = mapped_column(Text)
    technical_deviations: Mapped[str | None] = mapped_column(Text)
    previous_price: Mapped[Decimal | None] = mapped_column(Numeric(16, 2))
    review_state: Mapped[str | None] = mapped_column(Text, default="pending")


class MeetingDetails(Base):
    __tablename__ = "meeting_details"

    object_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("business_object.id", ondelete="CASCADE"), primary_key=True
    )
    scheduled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    duration_minutes: Mapped[int | None] = mapped_column(Integer)
    location_or_link: Mapped[str | None] = mapped_column(Text)
    purpose: Mapped[str | None] = mapped_column(Text)
    agenda: Mapped[str | None] = mapped_column(Text)
    calendar_event_ref: Mapped[str | None] = mapped_column(Text)
    participants: Mapped[list] = mapped_column(JSONB, default=list)
    minutes: Mapped[str | None] = mapped_column(Text)
    decisions: Mapped[list] = mapped_column(JSONB, default=list)
    for_object_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("business_object.id", ondelete="SET NULL")
    )


class EventDetails(Base):
    __tablename__ = "event_details"

    object_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("business_object.id", ondelete="CASCADE"), primary_key=True
    )
    event_kind: Mapped[str | None] = mapped_column(Text)
    starts_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    venue: Mapped[str | None] = mapped_column(Text)
    attending_users: Mapped[list] = mapped_column(JSONB, default=list)
    expected_leads: Mapped[list] = mapped_column(JSONB, default=list)
    follow_up_required: Mapped[bool] = mapped_column(Boolean, default=False)


class InformationDetails(Base):
    __tablename__ = "information_details"

    object_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("business_object.id", ondelete="CASCADE"), primary_key=True
    )
    topic: Mapped[str | None] = mapped_column(Text)
    info_type: Mapped[str | None] = mapped_column(Text)
    tags: Mapped[list] = mapped_column(JSONB, default=list)
    knowledge_candidate: Mapped[bool] = mapped_column(Boolean, default=False)


class TaskDetails(Base):
    __tablename__ = "task_details"

    object_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("business_object.id", ondelete="CASCADE"), primary_key=True
    )
    parent_object_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("business_object.id", ondelete="SET NULL")
    )
    assignee_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("app_user.id"))
    task_status: Mapped[TaskStatus] = mapped_column(
        task_status_enum, default=TaskStatus.open
    )
    blocked_reason: Mapped[str | None] = mapped_column(Text)
    dependency_task_ids: Mapped[list] = mapped_column(JSONB, default=list)


class PurchaseOrderDetails(Base):
    __tablename__ = "purchase_order_details"

    object_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("business_object.id", ondelete="CASCADE"), primary_key=True
    )
    po_numbers: Mapped[list] = mapped_column(JSONB, default=list)
    po_direction: Mapped[str | None] = mapped_column(Text)  # VPS_TO_SUPPLIER | CUSTOMER_TO_VPS
    po_value: Mapped[Decimal | None] = mapped_column(Numeric(16, 2))
    currency: Mapped[str | None] = mapped_column(Text)
    delivery_date: Mapped[date | None] = mapped_column(Date)
    product_or_service: Mapped[str | None] = mapped_column(Text)


class PurchaseDetails(Base):
    __tablename__ = "purchase_details"

    object_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("business_object.id", ondelete="CASCADE"), primary_key=True
    )
    item_or_service: Mapped[str | None] = mapped_column(Text)
    procurement_stage: Mapped[str | None] = mapped_column(Text)
    estimated_value: Mapped[Decimal | None] = mapped_column(Numeric(16, 2))
    currency: Mapped[str | None] = mapped_column(Text)


class FinanceAccountsDetails(Base):
    __tablename__ = "finance_accounts_details"

    object_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("business_object.id", ondelete="CASCADE"), primary_key=True
    )
    document_kind: Mapped[str | None] = mapped_column(Text)  # invoice | payment | credit_note | …
    document_number: Mapped[str | None] = mapped_column(Text)
    amount: Mapped[Decimal | None] = mapped_column(Numeric(16, 2))
    currency: Mapped[str | None] = mapped_column(Text)
    due_date: Mapped[date | None] = mapped_column(Date)
    party_role: Mapped[str | None] = mapped_column(Text)  # customer | supplier


class EngineeringDetails(Base):
    __tablename__ = "engineering_details"

    object_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("business_object.id", ondelete="CASCADE"), primary_key=True
    )
    topic: Mapped[str | None] = mapped_column(Text)
    project_name: Mapped[str | None] = mapped_column(Text)
    work_kind: Mapped[str | None] = mapped_column(Text)  # engineering | project
