from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field


class BusinessObjectOut(BaseModel):
    id: UUID
    code: str
    object_type: str
    title: str
    description: str | None = None
    organization_id: UUID | None = None
    owner_id: UUID | None = None
    owner_name: str | None = None
    owner_email: str | None = None
    owner_label: str | None = None
    priority: str
    status: str
    next_action: str | None = None
    next_action_owner_id: UUID | None = None
    due_at: datetime | None = None
    due_is_inferred: bool = False
    latest_email_at: datetime | None = None
    mailboxes: list[str] = Field(default_factory=list)
    ai_summary: str | None = None
    classification_category: str | None = None
    ai_confidence: Decimal | None = None
    is_at_risk: bool = False
    is_follow_up: bool = False
    business_intent: str | None = None
    action_required: bool = False
    urgency: str | None = None
    classification_deadline: date | None = None
    customer_or_supplier: str | None = None
    entity_name: str | None = None
    classifier_version: str | None = None
    classified_at: datetime | None = None
    estimated_value: Decimal | None = None
    currency: str = "INR"
    # External company label(s) from email domains (vpstechnics.in excluded)
    party_company: str | None = None
    party_domains: list[str] = Field(default_factory=list)
    created_at: datetime | None = None
    updated_at: datetime | None = None

    model_config = {"from_attributes": True}


class BusinessObjectPatch(BaseModel):
    title: str | None = None
    owner_id: UUID | None = None
    status: str | None = None
    priority: str | None = None
    due_at: datetime | None = None
    next_action: str | None = None
    organization_id: UUID | None = None
    # Display company name (stored as entity_name; preferred over email-domain labels)
    party_company: str | None = None
    entity_name: str | None = None


class TypeDetailsPatch(BaseModel):
    """Partial update for the object's type-specific details row."""

    fields: dict[str, Any] = Field(default_factory=dict)


class ActivityOut(BaseModel):
    id: UUID
    object_id: UUID
    occurred_at: datetime | None = None
    activity_type: str
    description: str | None = None
    original_text: str | None = None
    source_ref: str | None = None
    ai_interpretation: dict | None = None
    changes: dict | None = None
    # Email participants when activity is linked to a raw_email
    from_email: str | None = None
    to_emails: list[str] = Field(default_factory=list)
    cc_emails: list[str] = Field(default_factory=list)
    bcc_emails: list[str] = Field(default_factory=list)

    model_config = {"from_attributes": True}


class TriageItemOut(BaseModel):
    raw_email_id: UUID
    subject: str | None = None
    from_email: str | None = None
    received_at: datetime | None = None
    triage_state: str
    processing_state: str
    object_id: UUID | None = None
    object_code: str | None = None
    object_type: str | None = None
    classification_category: str | None = None
    ai_confidence: Decimal | None = None
    ai_summary: str | None = None
    business_intent: str | None = None
    action_required: bool = False
    urgency: str | None = None
    classification_deadline: date | None = None
    customer_or_supplier: str | None = None
    entity_name: str | None = None
    suggested_owner_id: UUID | None = None
    suggested_due_at: datetime | None = None
    organization_id: UUID | None = None
    mailbox_count: int = 1
    mailboxes: list[str] = Field(default_factory=list)


class TriageDetailOut(TriageItemOut):
    """Full email content for triage review / classify."""

    to_emails: list[str] = Field(default_factory=list)
    cc_emails: list[str] = Field(default_factory=list)
    body_text: str | None = None
    body_html: str | None = None
    attachments: list[dict[str, Any]] = Field(default_factory=list)


class ClassifyIn(BaseModel):
    classification_category: str


class FollowUpIn(BaseModel):
    enabled: bool


class QuotationSentIn(BaseModel):
    """Manual mark that a quotation was sent to the customer."""

    sent_at: datetime | None = None


class TriageDecisionIn(BaseModel):
    action: str  # accept | reject | reassign | edit
    object_type: str | None = None
    owner_id: UUID | None = None
    due_at: datetime | None = None
    priority: str | None = None
    organization_id: UUID | None = None
    title: str | None = None
    next_action: str | None = None
    create_organization_name: str | None = None


class EnrichmentIn(BaseModel):
    text: str
    kind: str = "note"  # note | phone_call | verbal_conversation


class EnrichmentProposalOut(BaseModel):
    activity_id: UUID | None = None
    summary: str | None = None
    field_updates: list[dict] = Field(default_factory=list)
    suggested_tasks: list[dict] = Field(default_factory=list)
    commitments: list[dict] = Field(default_factory=list)


class EnrichmentConfirmIn(BaseModel):
    activity_id: UUID
    apply_field_updates: bool = True
    apply_tasks: bool = True
    task_assignees: dict[str, UUID] | None = None


class OrganizationIn(BaseModel):
    legal_name: str
    org_type: str = "customer"
    aliases: list[str] = Field(default_factory=list)
    email_domains: list[str] = Field(default_factory=list)
    industry: str | None = None
    location: str | None = None


class OrganizationOut(OrganizationIn):
    id: UUID

    model_config = {"from_attributes": True}


class ContactIn(BaseModel):
    full_name: str
    organization_id: UUID | None = None
    email_addresses: list[str] = Field(default_factory=list)
    phone_numbers: list[str] = Field(default_factory=list)
    role: str | None = None


class ContactOut(ContactIn):
    id: UUID

    model_config = {"from_attributes": True}


class RoutingRuleIn(BaseModel):
    name: str
    match_type: str | None = None
    match_keywords: list[str] = Field(default_factory=list)
    match_domain: str | None = None
    set_owner_id: UUID | None = None
    set_team_id: UUID | None = None
    set_priority: str | None = None
    is_active: bool = True


class AssigneeIn(BaseModel):
    name: str
    email: str
    is_active: bool = True


class AssigneeOut(BaseModel):
    id: UUID
    name: str
    email: str
    source: str
    is_active: bool
    label: str
    local_part: str

    model_config = {"from_attributes": True}


class ControlTowerOut(BaseModel):
    overdue: int
    due_today: int
    due_this_week: int
    new_rfqs: int
    new_service: int
    waiting_external: int
    waiting_internal: int
    unowned: int
    at_risk: int
    meetings_today: int
    meetings_this_week: int
    rfq_open: int
    rfq_pipeline_value: Decimal
    service_open: int
    service_critical: int
    supplier_pending: int


class BusinessObjectPage(BaseModel):
    items: list[BusinessObjectOut]
    total: int
    page: int
    page_size: int


class TriageItemPage(BaseModel):
    items: list[TriageItemOut]
    total: int
    page: int
    page_size: int


class MyWorkBucket(BaseModel):
    overdue: list[BusinessObjectOut]
    today: list[BusinessObjectOut]
    this_week: list[BusinessObjectOut]
    waiting: list[BusinessObjectOut]
    new: list[BusinessObjectOut]


class IngestHealthOut(BaseModel):
    pulled: int
    pending: int
    classified: int
    linked: int
    review: int
    error: int
    ignored: int
