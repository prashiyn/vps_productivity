"""Assignees for ownership (mailbox-derived + Admin-managed)."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base


class Assignee(Base):
    """Named person/mailbox that can own a business object.

    Distinct from AppUser (who can log into WCT). Seeded from scraped Gmail
    mailboxes (local-part as display name) and extended via Admin CRUD.
    """

    __tablename__ = "assignee"
    __table_args__ = (UniqueConstraint("email", name="uq_assignee_email"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    email: Mapped[str] = mapped_column(Text, nullable=False)
    # mailbox | manual
    source: Mapped[str] = mapped_column(Text, nullable=False, default="manual")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    # When false, hidden from Triage/Work/Thread owner droplists (still in Admin).
    show_in_picker: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    @property
    def local_part(self) -> str:
        email = (self.email or "").strip()
        if "@" in email:
            return email.split("@", 1)[0]
        return email or self.name

    @property
    def label(self) -> str:
        """Short label for UI — prefer mailbox local-part."""
        lp = self.local_part
        if self.source == "mailbox":
            return lp
        if self.name and self.name.lower() != lp.lower():
            return f"{self.name} ({lp})"
        return self.name or lp
