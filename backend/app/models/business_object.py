import uuid
from datetime import date, datetime
from decimal import Decimal

from typing import Any

from sqlalchemy import Boolean, Computed, Date, DateTime, ForeignKey, Numeric, Text, func
from sqlalchemy.dialects.postgresql import TSVECTOR, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base
from app.models.enums import (
    ObjectType,
    Priority,
    SourceType,
    UniversalStatus,
    object_type_enum,
    priority_enum,
    source_type_enum,
    universal_status_enum,
)


class BusinessObject(Base):
    __tablename__ = "business_object"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    code: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    object_type: Mapped[ObjectType] = mapped_column(object_type_enum, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str | None] = mapped_column(Text)

    organization_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organization.id", ondelete="SET NULL")
    )
    primary_contact_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("contact.id", ondelete="SET NULL")
    )
    owner_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("assignee.id", ondelete="SET NULL")
    )
    team_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("team.id", ondelete="SET NULL")
    )

    priority: Mapped[Priority] = mapped_column(priority_enum, default=Priority.medium)
    status: Mapped[UniversalStatus] = mapped_column(
        universal_status_enum, default=UniversalStatus.new
    )
    type_status: Mapped[str | None] = mapped_column(Text)

    next_action: Mapped[str | None] = mapped_column(Text)
    next_action_owner_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("app_user.id", ondelete="SET NULL")
    )
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    due_is_inferred: Mapped[bool] = mapped_column(Boolean, default=False)

    source_type_val: Mapped[SourceType] = mapped_column(
        source_type_enum, default=SourceType.manual
    )
    source_ref: Mapped[str | None] = mapped_column(Text)

    ai_summary: Mapped[str | None] = mapped_column(Text)
    ai_confidence: Mapped[Decimal | None] = mapped_column(Numeric(4, 3))
    is_at_risk: Mapped[bool] = mapped_column(Boolean, default=False)

    # docs/08 classification intelligence
    business_intent: Mapped[str | None] = mapped_column(Text)
    action_required: Mapped[bool] = mapped_column(Boolean, default=False)
    urgency: Mapped[str | None] = mapped_column(Text)
    classification_deadline: Mapped[date | None] = mapped_column(Date)
    customer_or_supplier: Mapped[str | None] = mapped_column(Text)
    entity_name: Mapped[str | None] = mapped_column(Text)
    classifier_version: Mapped[str | None] = mapped_column(Text)
    classified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Denormalized classifier label + summary family (docs/10 §9) — user-facing identity
    primary_category: Mapped[str | None] = mapped_column(Text)
    summary_family: Mapped[str | None] = mapped_column(Text)

    # Phase 2 (docs/13): clock for waiting states; dated follow-up owned by a login user.
    waiting_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    follow_up_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    follow_up_note: Mapped[str | None] = mapped_column(Text)
    follow_up_owner_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("app_user.id", ondelete="SET NULL")
    )

    estimated_value: Mapped[Decimal | None] = mapped_column(Numeric(16, 2))
    currency: Mapped[str] = mapped_column(Text, default="INR")

    # Generated ALWAYS AS … STORED in Postgres (docs/05); never write from app.
    search_tsv: Mapped[Any | None] = mapped_column(
        TSVECTOR,
        Computed(
            "to_tsvector('simple', coalesce(title,'') || ' ' || "
            "coalesce(description,'') || ' ' || coalesce(ai_summary,''))",
            persisted=True,
        ),
    )

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    activities = relationship("Activity", back_populates="object", cascade="all, delete-orphan")


class ObjectRelationship(Base):
    __tablename__ = "object_relationship"

    from_object_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("business_object.id", ondelete="CASCADE"), primary_key=True
    )
    to_object_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("business_object.id", ondelete="CASCADE"), primary_key=True
    )
    relation: Mapped[str] = mapped_column(Text, primary_key=True, default="related")


class ObjectPerson(Base):
    __tablename__ = "object_person"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    object_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("business_object.id", ondelete="CASCADE")
    )
    contact_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("contact.id", ondelete="CASCADE")
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("app_user.id", ondelete="CASCADE")
    )
    role: Mapped[str | None] = mapped_column(Text)
