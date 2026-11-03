"""Pydantic AI contracts (docs/06 §7). Parse-or-fail — never silently coerce bad model output."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator


# --- Classification taxonomy (docs/06 §4) ---

CLASSIFICATION_CATEGORIES: tuple[str, ...] = (
    "RFQ",
    "INQUIRY",
    "SERVICE_REQUEST",
    "SUPPLIER_QUOTATION",
    "SUPPLIER_COMMUNICATION",
    "CUSTOMER_COMMUNICATION",
    "MEETING",
    "EVENT",
    "EXHIBITION",
    "INFORMATION",
    "PUBLICATIONS",
    "INVOICE",
    "FINANCE_ACCOUNTS",
    "COMMERCIAL",
    "PURCHASE",
    "PURCHASE_ORDER",
    "ENGINEERING",
    "PROJECT",
    "COMPLAINT",
    "INTERNAL",
    "PERSONAL",
    "IRRELEVANT",
    "IGNORE",
    "DUBIOUS",
    "UNKNOWN",
)

# AI may emit PERSONAL/IRRELEVANT. IGNORE / DUBIOUS are human-only.
IGNORE_CATEGORIES: frozenset[str] = frozenset({"PERSONAL", "IRRELEVANT", "IGNORE"})
MANUAL_ONLY_CATEGORIES: frozenset[str] = frozenset({"IGNORE", "DUBIOUS"})
AI_CLASSIFICATION_CATEGORIES: tuple[str, ...] = tuple(
    c for c in CLASSIFICATION_CATEGORIES if c not in MANUAL_ONLY_CATEGORIES
)

CATEGORY_TO_OBJECT_TYPE: dict[str, str] = {
    "RFQ": "rfq",
    "INQUIRY": "rfq",
    "SERVICE_REQUEST": "service_request",
    "SUPPLIER_QUOTATION": "supplier_quote",
    "SUPPLIER_COMMUNICATION": "information",
    "CUSTOMER_COMMUNICATION": "information",
    "MEETING": "meeting",
    "EVENT": "event",
    "EXHIBITION": "event",
    "INFORMATION": "information",
    "PUBLICATIONS": "information",
    "INVOICE": "finance_accounts",
    "FINANCE_ACCOUNTS": "finance_accounts",
    "COMMERCIAL": "finance_accounts",
    "PURCHASE": "purchase",
    "PURCHASE_ORDER": "purchase_order",
    "ENGINEERING": "engineering",
    "PROJECT": "engineering",
    "COMPLAINT": "service_request",
    "INTERNAL": "information",
    "DUBIOUS": "information",
}

# Category-level code overrides (engine TYPE_PREFIX is the default).
# INVOICE shares finance_accounts engine type with FINANCE_ACCOUNTS / COMMERCIAL.
CATEGORY_CODE_PREFIX: dict[str, str] = {
    "PURCHASE_ORDER": "PO",
    "INVOICE": "INV",
    "FINANCE_ACCOUNTS": "FIN",
    "COMMERCIAL": "FIN",
    "PURCHASE": "PUR",
    "ENGINEERING": "ENG",
    "PROJECT": "ENG",
}

# Categories that must stay actionable even if somehow still on information.
ACTIONABLE_CATEGORIES: frozenset[str] = frozenset(
    {
        "PURCHASE_ORDER",
        "INVOICE",
        "FINANCE_ACCOUNTS",
        "COMMERCIAL",
        "PURCHASE",
        "PROJECT",
        "ENGINEERING",
    }
)

# Work List type tabs. Filtered by classification category, not object_type.
# FOLLOW_UP is not a category — it is a tag that can sit on any item.
WORK_LIST_TABS: dict[str, tuple[str, ...]] = {
    "quotations": ("RFQ", "INQUIRY"),
    "service": ("SERVICE_REQUEST", "COMPLAINT"),
    "suppliers": ("SUPPLIER_QUOTATION", "SUPPLIER_COMMUNICATION", "PURCHASE"),
    "customer": ("CUSTOMER_COMMUNICATION", "COMMERCIAL"),
    "finance": ("FINANCE_ACCOUNTS", "INVOICE"),
    "purchase_orders": ("PURCHASE_ORDER",),
    "project": ("PROJECT", "ENGINEERING"),
    "meetings_events": ("MEETING", "EVENT", "EXHIBITION"),
    "publications": ("PUBLICATIONS",),
    "information": ("INFORMATION", "INTERNAL"),
    "dubious": ("DUBIOUS",),
}
WORK_LIST_TAB_ALIASES: dict[str, str] = {"supplier_quotes": "suppliers"}


# --- Context inputs for AIService ---


class EmailContext(BaseModel):
    raw_email_id: str | None = None
    subject: str | None = None
    from_email: str | None = None
    to_emails: list[str] = Field(default_factory=list)
    cc_emails: list[str] = Field(default_factory=list)
    body_text: str | None = None
    received_at: datetime | None = None
    attachment_names: list[str] = Field(default_factory=list)
    organization_hint: str | None = None
    contact_hint: str | None = None


class ThreadContext(BaseModel):
    object_code: str | None = None
    title: str | None = None
    object_type: str | None = None
    status: str | None = None
    ai_summary: str | None = None
    recent_activities: list[str] = Field(default_factory=list)
    email_snippets: list[str] = Field(default_factory=list)
    # Category-aware summarizer context (docs/09)
    primary_category: str | None = None
    classification: dict[str, Any] = Field(default_factory=dict)
    extraction: dict[str, Any] = Field(default_factory=dict)
    object_fields: dict[str, Any] = Field(default_factory=dict)
    messages: list[dict[str, Any]] = Field(default_factory=list)


class ObjectContext(BaseModel):
    object_code: str
    object_type: str
    title: str | None = None
    organization_name: str | None = None
    status: str | None = None
    details: dict[str, Any] = Field(default_factory=dict)


# --- §7.1 Classification (docs/08) ---

BUSINESS_INTENTS: tuple[str, ...] = (
    "request_quotation",
    "request_information",
    "request_service",
    "report_problem",
    "raise_complaint",
    "provide_quotation",
    "provide_information",
    "provide_publication",
    "request_meeting",
    "confirm_meeting",
    "reschedule_meeting",
    "invite_to_event",
    "invite_to_exhibition",
    "provide_invoice",
    "request_payment",
    "confirm_payment",
    "provide_receipt",
    "request_finance_approval",
    "report_discrepancy",
    "tax_compliance",
    "reconciliation_update",
    "discuss_commercial_terms",
    "place_purchase_order",
    "request_purchase",
    "provide_supplier_update",
    "request_supplier_action",
    "technical_question",
    "technical_review",
    "engineering_action",
    "project_update",
    "project_coordination",
    "project_action",
    "customer_update",
    "supplier_update",
    "internal_coordination",
    "internal_information",
    "follow_up",
    "acknowledgement",
    "share_document",
    "notification",
    "other",
    "unknown",
)

UrgencyLiteral = Literal["CRITICAL", "HIGH", "MEDIUM", "LOW", "NONE", "UNKNOWN"]
PartyLiteral = Literal["customer", "supplier", "internal", "other_external", "unknown"]
CLASSIFIER_VERSION = "v4"


class CategoryScore(BaseModel):
    category: str
    score: float = Field(ge=0.0, le=1.0)


class ClassificationResult(BaseModel):
    primary_category: str
    confidence: float = Field(ge=0.0, le=1.0)
    distribution: list[CategoryScore] = Field(default_factory=list)
    is_reply_to_existing: bool = False
    is_follow_up: bool = False
    business_intent: str = "unknown"
    action_required: bool = False
    urgency: UrgencyLiteral = "UNKNOWN"
    deadline: date | str | None = None
    customer_or_supplier: PartyLiteral = "unknown"
    entity_name: str | None = None
    reasoning_brief: str | None = None
    model_ref: str | None = None
    classifier_version: str = CLASSIFIER_VERSION

    @field_validator("primary_category")
    @classmethod
    def _normalize_category(cls, v: str) -> str:
        return v.strip().upper().replace(" ", "_").replace("/", "_")

    @field_validator("business_intent")
    @classmethod
    def _normalize_intent(cls, v: str) -> str:
        normalized = v.strip().lower().replace(" ", "_").replace("-", "_")
        if normalized not in BUSINESS_INTENTS:
            raise ValueError(f"Invalid business_intent: {v}")
        return normalized

    @field_validator("urgency", mode="before")
    @classmethod
    def _normalize_urgency(cls, v: Any) -> str:
        if v is None or v == "":
            return "UNKNOWN"
        return str(v).strip().upper()

    @field_validator("customer_or_supplier", mode="before")
    @classmethod
    def _normalize_party(cls, v: Any) -> str:
        if v is None or v == "":
            return "unknown"
        return str(v).strip().lower().replace(" ", "_")

    @field_validator("deadline", mode="before")
    @classmethod
    def _normalize_deadline(cls, v: Any) -> date | str | None:
        if v is None or v == "":
            return None
        if isinstance(v, date) and not isinstance(v, datetime):
            return v
        text = str(v).strip()
        if len(text) >= 10:
            return date.fromisoformat(text[:10])
        raise ValueError(f"deadline must be YYYY-MM-DD or null, got: {v}")

    @model_validator(mode="after")
    def _follow_up_is_a_tag(self):
        if self.primary_category == "FOLLOW_UP":
            self.primary_category = "UNKNOWN"
            self.is_follow_up = True
        # IGNORE / DUBIOUS are manual-only — never accept them from the model.
        if self.primary_category in MANUAL_ONLY_CATEGORIES:
            self.primary_category = "UNKNOWN"
        return self


# --- §7.2 Extraction ---


class DeadlineInfo(BaseModel):
    value: date | datetime | str | None = None
    explicit: bool = True


class ExtractionResult(BaseModel):
    """RFQ-focused extraction with fields reusable across categories."""

    organization_name: str | None = None
    contact_name: str | None = None
    intent: str | None = None
    priority: Literal["low", "medium", "high", "critical"] | None = None
    deadline: DeadlineInfo | None = None
    product_requested: str | None = None
    technical_requirements: str | None = None
    requested_actions: list[str] = Field(default_factory=list)
    missing_information: list[str] = Field(default_factory=list)
    estimated_value: float | None = None
    currency: str | None = None
    attachments_referenced: list[str] = Field(default_factory=list)
    summary_one_liner: str | None = None
    field_confidences: dict[str, float] = Field(default_factory=dict)
    # Generic / non-RFQ extras (ignored when unknown on details tables)
    extra_fields: dict[str, Any] = Field(default_factory=dict)
    model_ref: str | None = None


# --- §7.3 Enrichment ---


class FieldUpdate(BaseModel):
    field: str
    value: Any
    confidence: float = Field(ge=0.0, le=1.0)


class SuggestedTask(BaseModel):
    title: str
    due: date | datetime | str | None = None


class CommitmentDraft(BaseModel):
    party: Literal["vps", "customer", "supplier"]
    text: str
    due: date | datetime | str | None = None


class EnrichmentResult(BaseModel):
    activity_type: str = "verbal_conversation"
    summary: str
    field_updates: list[FieldUpdate] = Field(default_factory=list)
    suggested_tasks: list[SuggestedTask] = Field(default_factory=list)
    commitments: list[CommitmentDraft] = Field(default_factory=list)
    model_ref: str | None = None


class Commitment(BaseModel):
    """Phase-2 extract_commitments shape (stubbed on AIService)."""

    party: Literal["vps", "customer", "supplier"]
    text: str
    due: date | datetime | str | None = None
    model_ref: str | None = None


# --- § docs/09 Thread summary ---


WaitingParty = Literal["VPS", "CUSTOMER", "SUPPLIER", "OTHER", "NONE", "UNKNOWN"]
CommitmentParty = Literal["VPS", "CUSTOMER", "SUPPLIER", "OTHER"]


class WaitingFor(BaseModel):
    party_waiting: WaitingParty = "UNKNOWN"
    waiting_on: str | None = None
    waiting_from: str | None = None


class SummaryCommitment(BaseModel):
    party: CommitmentParty
    commitment: str
    deadline: date | str | None = None

    @field_validator("deadline", mode="before")
    @classmethod
    def _norm_deadline(cls, v: Any) -> date | str | None:
        if v is None or v == "":
            return None
        if isinstance(v, date) and not isinstance(v, datetime):
            return v
        text = str(v).strip()
        if len(text) >= 10:
            return date.fromisoformat(text[:10])
        return None


class ThreadSummaryResult(BaseModel):
    summary: str
    current_status: str | None = None
    waiting_for: WaitingFor = Field(default_factory=WaitingFor)
    blocker: str | None = None
    next_action: str | None = None
    risk: str | None = None
    important_deadline: date | str | None = None
    commitments: list[SummaryCommitment] = Field(default_factory=list)
    model_ref: str | None = None

    @field_validator("important_deadline", mode="before")
    @classmethod
    def _norm_important_deadline(cls, v: Any) -> date | str | None:
        if v is None or v == "":
            return None
        if isinstance(v, date) and not isinstance(v, datetime):
            return v
        text = str(v).strip()
        if len(text) >= 10:
            return date.fromisoformat(text[:10])
        return None
