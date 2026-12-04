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
    summary_family: str | None = None
    ai_confidence: Decimal | None = None
    is_at_risk: bool = False
    is_follow_up: bool = False
    tags: list[str] = Field(default_factory=list)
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
    waiting_since: datetime | None = None
    follow_up_at: datetime | None = None
    follow_up_note: str | None = None
    follow_up_owner_id: UUID | None = None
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
    # Number or text (25L / 2.8Cr / 25,00,000) — parsed server-side
    estimated_value: Any | None = None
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
    # Pending/needs_review emails on the same business object (collapsed Triage card).
    related_email_count: int = 1


class TriageDetailOut(TriageItemOut):
    """Full email content for triage review / classify."""

    to_emails: list[str] = Field(default_factory=list)
    cc_emails: list[str] = Field(default_factory=list)
    body_text: str | None = None
    body_html: str | None = None
    attachments: list[dict[str, Any]] = Field(default_factory=list)


class ClassifyIn(BaseModel):
    classification_category: str


class BulkClassifyItem(BaseModel):
    raw_email_id: UUID
    classification_category: str
    owner_id: UUID | None = None


class BulkClassifyIn(BaseModel):
    items: list[BulkClassifyItem] = Field(default_factory=list)


class FollowUpIn(BaseModel):
    enabled: bool


class FollowUpScheduleIn(BaseModel):
    follow_up_at: datetime
    follow_up_note: str | None = None
    follow_up_owner_id: UUID | None = None


class FollowUpPromoteIn(BaseModel):
    mode: str  # next_action | task


class TaskCreateIn(BaseModel):
    title: str
    due_at: datetime | None = None
    assignee_id: UUID | None = None


class TaskPatchIn(BaseModel):
    title: str | None = None
    due_at: datetime | None = None
    assignee_id: UUID | None = None
    task_status: str | None = None
    blocked_reason: str | None = None
    due_set: bool = False
    assignee_set: bool = False


class CommitmentConfirmItem(BaseModel):
    party: str
    text: str
    due_at: datetime | None = None


class CommitmentConfirmIn(BaseModel):
    items: list[CommitmentConfirmItem] = Field(default_factory=list)


class ObjectTagsIn(BaseModel):
    tag_keys: list[str] = Field(default_factory=list)


class OperatorLabelIn(BaseModel):
    kind: str  # category | tag
    key: str
    label: str
    is_active: bool = True
    sort_order: int = 0
    config: dict[str, Any] = Field(default_factory=dict)


class OperatorLabelPatch(BaseModel):
    key: str | None = None
    label: str | None = None
    is_active: bool | None = None
    sort_order: int | None = None
    config: dict[str, Any] | None = None


class OperatorLabelOut(BaseModel):
    id: UUID
    kind: str
    key: str
    label: str
    is_active: bool
    sort_order: int
    config: dict[str, Any] = Field(default_factory=dict)

    model_config = {"from_attributes": True}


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
    confirmed: bool = False


class EnrichmentConfirmIn(BaseModel):
    activity_id: UUID
    apply_field_updates: bool = True
    apply_tasks: bool = True
    apply_commitments: bool = True
    selected_fields: list[str] | None = None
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


class ObjectTypeOptionOut(BaseModel):
    value: str
    label: str


class ObjectTypesOut(BaseModel):
    items: list[ObjectTypeOptionOut]


class ClassificationRuleIn(BaseModel):
    name: str
    match_category: str
    match_mailbox: str | None = None
    min_confidence: float = 0.80
    promote_to: str = "pre_confirmed"
    is_active: bool = True


class ClassificationRulePatch(BaseModel):
    name: str | None = None
    match_category: str | None = None
    match_mailbox: str | None = None
    min_confidence: float | None = None
    promote_to: str | None = None
    is_active: bool | None = None


class ClassificationRuleOut(BaseModel):
    id: UUID
    name: str
    match_category: str
    match_mailbox: str | None = None
    min_confidence: float = 0.80
    promote_to: str = "pre_confirmed"
    is_active: bool = True

    model_config = {"from_attributes": True}


class OwnerAssignmentRuleIn(BaseModel):
    name: str
    match_category: str
    set_owner_id: UUID
    is_active: bool = True


class OwnerAssignmentRulePatch(BaseModel):
    name: str | None = None
    match_category: str | None = None
    set_owner_id: UUID | None = None
    is_active: bool | None = None


class OwnerAssignmentRuleOut(BaseModel):
    id: UUID
    name: str
    match_category: str
    set_owner_id: UUID | None = None
    set_owner_label: str | None = None
    is_active: bool = True
    assigned_count: int | None = None


class RoutingRuleIn(BaseModel):
    name: str
    match_type: str | None = None
    match_keywords: list[str] = Field(default_factory=list)
    match_domain: str | None = None
    set_owner_id: UUID | None = None
    set_team_id: UUID | None = None
    set_priority: str | None = None
    is_active: bool = True


class RoutingRulePatch(BaseModel):
    name: str | None = None
    match_type: str | None = None
    match_keywords: list[str] | None = None
    match_domain: str | None = None
    set_owner_id: UUID | None = None
    set_team_id: UUID | None = None
    set_priority: str | None = None
    is_active: bool | None = None


class RoutingRuleOut(BaseModel):
    id: UUID
    name: str
    match_type: str | None = None
    match_keywords: list[str] = Field(default_factory=list)
    match_domain: str | None = None
    set_owner_id: UUID | None = None
    set_owner_label: str | None = None
    set_team_id: UUID | None = None
    set_priority: str | None = None
    is_active: bool = True


class AssigneeIn(BaseModel):
    name: str
    email: str
    is_active: bool = True
    show_in_picker: bool = True


class AssigneeOut(BaseModel):
    id: UUID
    name: str
    email: str
    source: str
    is_active: bool
    show_in_picker: bool = True
    label: str
    local_part: str
    # Option C: login role from app_user (read-only on assignees UI)
    login_user_id: UUID | None = None
    login_role: str | None = None
    has_login: bool = False

    model_config = {"from_attributes": True}


class AppUserIn(BaseModel):
    email: str
    full_name: str
    role: str = "member"
    is_active: bool = True
    password: str | None = None


class AppUserOut(BaseModel):
    id: UUID
    email: str
    full_name: str
    role: str
    is_active: bool
    has_password: bool = False


class PasswordLoginIn(BaseModel):
    email: str
    password: str


class TeamIn(BaseModel):
    name: str
    lead_user_id: UUID | None = None


class TeamOut(BaseModel):
    id: UUID
    name: str
    lead_user_id: UUID | None = None
    member_ids: list[UUID] = Field(default_factory=list)


class TeamMembersIn(BaseModel):
    user_ids: list[UUID] = Field(default_factory=list)


class IngestConfigOut(BaseModel):
    mailboxes: list[str] = Field(default_factory=list)
    poll_interval_seconds: int
    bootstrap_query: str
    credentials_path: str
    pre_ai_deny_domains: list[str] = Field(default_factory=list)
    pre_ai_deny_senders: list[str] = Field(default_factory=list)
    pre_ai_deny_labels: list[str] = Field(default_factory=list)
    ai_confidence_auto: float = 0.95
    ai_confidence_suggest: float = 0.80
    acceptance_window_days: int = 7
    acceptance_capture_target: float = 0.95
    acceptance_classification_target: float = 0.90


class AtRiskConfigOut(BaseModel):
    inactivity_days: int = 7
    waiting_external_days: int = 5
    rfq_missing_info_near_days: int = 3
    enabled: bool = True


class AtRiskConfigIn(BaseModel):
    inactivity_days: int = Field(7, ge=1, le=365)
    waiting_external_days: int = Field(5, ge=1, le=365)
    rfq_missing_info_near_days: int = Field(3, ge=1, le=90)
    enabled: bool = True
    refresh_now: bool = False


class ValuePriorityConfigOut(BaseModel):
    """INR thresholds: value > high_above → high; value < low_below → low; else medium."""

    high_above_inr: Decimal = Decimal("20000000")
    low_below_inr: Decimal = Decimal("3000000")
    auto_apply_priority: bool = True
    enabled: bool = True


class ValuePriorityConfigIn(BaseModel):
    high_above_inr: Decimal = Field(Decimal("20000000"), ge=0)
    low_below_inr: Decimal = Field(Decimal("3000000"), ge=0)
    auto_apply_priority: bool = True
    enabled: bool = True


class ControlTowerOut(BaseModel):
    overdue: int
    due_today: int
    due_this_week: int
    new_rfqs: int
    new_service: int
    new_supplier: int = 0
    waiting_external: int
    waiting_internal: int
    waiting_supplier: int = 0
    unowned: int
    at_risk: int
    meetings_today: int
    meetings_this_week: int
    rfq_open: int
    rfq_awaiting_response: int = 0
    rfq_overdue: int = 0
    rfq_pipeline_value: Decimal
    service_open: int
    service_critical: int
    service_overdue: int = 0
    supplier_pending: int
    supplier_overdue: int = 0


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
    tasks_assigned: list[BusinessObjectOut] = Field(default_factory=list)
    follow_ups: list[BusinessObjectOut] = Field(default_factory=list)
    items: list[BusinessObjectOut] = Field(default_factory=list)
    categories: list[str] = Field(default_factory=list)


class IngestHealthOut(BaseModel):
    pulled: int
    pending: int
    classified: int
    linked: int
    auto_created: int = 0
    review: int
    error: int
    ignored: int
    window_days: int | None = None
    window: dict | None = None
    thresholds: dict | None = None
    checked_at: str | None = None


class NotificationOut(BaseModel):
    id: UUID
    kind: str
    title: str
    body: str | None = None
    object_id: UUID | None = None
    is_read: bool
    created_at: datetime | None = None


class MarkNotificationsReadIn(BaseModel):
    ids: list[UUID] = Field(default_factory=list)
