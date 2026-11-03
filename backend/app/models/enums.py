import enum

from sqlalchemy import Enum as SAEnum


class ObjectType(str, enum.Enum):
    rfq = "rfq"
    service_request = "service_request"
    supplier_quote = "supplier_quote"
    meeting = "meeting"
    event = "event"
    information = "information"
    task = "task"
    # Promoted from information (category-first → real engine types)
    purchase_order = "purchase_order"
    purchase = "purchase"
    finance_accounts = "finance_accounts"
    engineering = "engineering"


class UniversalStatus(str, enum.Enum):
    new = "new"
    triage = "triage"
    assigned = "assigned"
    in_progress = "in_progress"
    waiting_internal = "waiting_internal"
    waiting_external = "waiting_external"
    ready_for_review = "ready_for_review"
    ready_to_send = "ready_to_send"
    completed = "completed"
    cancelled = "cancelled"


class Priority(str, enum.Enum):
    low = "low"
    medium = "medium"
    high = "high"
    critical = "critical"


class OrgType(str, enum.Enum):
    customer = "customer"
    supplier = "supplier"
    both = "both"
    other = "other"


class UserRole(str, enum.Enum):
    admin = "admin"
    manager = "manager"
    member = "member"


class SourceType(str, enum.Enum):
    gmail = "gmail"
    calendar = "calendar"
    upload = "upload"
    manual = "manual"
    system = "system"


class ActivityType(str, enum.Enum):
    email_received = "email_received"
    email_sent = "email_sent"
    phone_call = "phone_call"
    meeting = "meeting"
    verbal_conversation = "verbal_conversation"
    note = "note"
    document_uploaded = "document_uploaded"
    status_change = "status_change"
    owner_change = "owner_change"
    priority_change = "priority_change"
    due_change = "due_change"
    task_created = "task_created"
    task_completed = "task_completed"
    comment = "comment"
    ai_action = "ai_action"


class TaskStatus(str, enum.Enum):
    open = "open"
    in_progress = "in_progress"
    blocked = "blocked"
    done = "done"
    cancelled = "cancelled"


class TriageState(str, enum.Enum):
    pending = "pending"
    accepted = "accepted"
    rejected = "rejected"
    needs_review = "needs_review"


class CommitmentParty(str, enum.Enum):
    vps = "vps"
    customer = "customer"
    supplier = "supplier"


def _enum(enum_cls: type[enum.Enum], name: str) -> SAEnum:
    return SAEnum(
        enum_cls,
        name=name,
        values_callable=lambda x: [e.value for e in x],
        create_constraint=True,
        native_enum=True,
    )


# Shared Postgres enum types (one per name)
object_type_enum = _enum(ObjectType, "object_type")
universal_status_enum = _enum(UniversalStatus, "universal_status")
priority_enum = _enum(Priority, "priority")
org_type_enum = _enum(OrgType, "org_type")
user_role_enum = _enum(UserRole, "user_role")
source_type_enum = _enum(SourceType, "source_type")
activity_type_enum = _enum(ActivityType, "activity_type")
task_status_enum = _enum(TaskStatus, "task_status")
triage_state_enum = _enum(TriageState, "triage_state")
commitment_party_enum = _enum(CommitmentParty, "commitment_party")
