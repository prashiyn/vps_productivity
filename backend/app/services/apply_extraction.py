"""Apply AI classification/extraction under the confidence gate (LLM never writes DB)."""

from __future__ import annotations

import logging
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.service import AIService, get_ai_service
from app.core.config import get_settings
from app.models.activity import Activity, AiExtraction, Commitment, RawEmail, RoutingRule
from app.models.business_object import BusinessObject
from app.models.enums import (
    ActivityType,
    CommitmentParty,
    ObjectType,
    Priority,
    SourceType,
    TriageState,
    UniversalStatus,
)
from app.ai.summary_families import resolve_summary_family
from app.schemas.ai_contracts import (
    CATEGORY_TO_OBJECT_TYPE,
    CLASSIFIER_VERSION,
    IGNORE_CATEGORIES,
    ClassificationResult,
    EmailContext,
    ExtractionResult,
    ThreadContext,
    ThreadSummaryResult,
)
from app.services.classification_rules import (
    mailboxes_for_raw,
    maybe_promote_gate,
    rule_id_str,
)
from app.services.email_body_clean import body_text_for_ai
from app.services.confidence_gate import GateOutcome, gate_confidence
from app.services.entity_resolution import resolve_entities
from app.services.object_documents import document_ids_from_attachments, link_documents_for_raw_email
from app.services.object_engine import DETAILS_CLS, create_business_object, write_audit
from app.services.quotation_follow_up import (
    handle_external_reply_after_quote,
    maybe_detect_quotation_sent_from_email,
)

logger = logging.getLogger(__name__)

TERMINAL_PROCESSING = frozenset({"classified", "linked", "ignored"})


def _gate_fields(outcome: GateOutcome, promoted_rule: Any | None = None) -> dict[str, Any]:
    fields: dict[str, Any] = {"gate": outcome.value}
    if promoted_rule is not None:
        fields["gate_promoted_by_rule"] = rule_id_str(promoted_rule)
        fields["gate_promoted_by_rule_name"] = getattr(promoted_rule, "name", None)
    return fields


class TransientLLMError(Exception):
    """Rate-limit / network blips — Celery should retry without parking as terminal error."""


def _is_transient_llm_error(exc: BaseException) -> bool:
    name = type(exc).__name__
    text = str(exc).lower()
    if name in {"RateLimitError", "ServiceUnavailableError", "APIConnectionError", "Timeout"}:
        return True
    markers = (
        "ratelimit",
        "rate_limit",
        "rate limit",
        "too many requests",
        "429",
        "tpm",
        "tokens per minute",
        "network is unreachable",
        "connection reset",
        "temporarily unavailable",
        "timeout",
    )
    return any(m in text for m in markers)


def apply_classification_and_extraction(
    db: Session,
    raw_email_id: uuid.UUID | str,
    ai_service: AIService | None = None,
    *,
    force: bool = False,
) -> dict[str, Any]:
    """Classify + extract once per canonical raw_email; create/update object under gate.

    Skips when processing_state is already classified/linked/ignored (duplicate sighting
    safety), unless force=True (reclassify). Invalid model JSON → processing_state=error +
    needs_review; never a bad write.
    """
    if isinstance(raw_email_id, str):
        raw_email_id = uuid.UUID(raw_email_id)

    raw = db.get(RawEmail, raw_email_id)
    if raw is None:
        return {"status": "not_found", "raw_email_id": str(raw_email_id)}

    # Double-check: never re-classify duplicate mailbox sightings / already-applied mail
    if not force and raw.processing_state in TERMINAL_PROCESSING:
        return {
            "status": "skipped",
            "reason": "already_processed",
            "processing_state": raw.processing_state,
            "raw_email_id": str(raw.id),
            "object_id": str(raw.object_id) if raw.object_id else None,
        }
    if (
        not force
        and raw.object_id is not None
        and raw.processing_state not in {"pending", "error", "review"}
    ):
        return {
            "status": "skipped",
            "reason": "already_linked",
            "raw_email_id": str(raw.id),
            "object_id": str(raw.object_id),
        }

    if force:
        raw.processing_state = "pending"
        raw.triage_state = TriageState.pending

    ai = ai_service or get_ai_service()
    settings = get_settings()
    field_threshold = settings.ai_confidence_suggest

    entity = resolve_entities(db, raw.from_email)
    email_ctx = _build_email_context(raw, entity)

    try:
        classification = ai.classify(email_ctx)
    except Exception as exc:
        if _is_transient_llm_error(exc):
            # Keep pending so a retry can continue; do not park as terminal error.
            logger.warning("classify transient failure for %s: %s", raw.id, exc)
            raw.processing_state = "pending"
            db.commit()
            raise TransientLLMError(str(exc)) from exc
        logger.exception("classify failed for %s", raw.id)
        raw.processing_state = "error"
        raw.triage_state = TriageState.needs_review
        db.commit()
        return {
            "status": "error",
            "stage": "classify",
            "error": str(exc),
            "raw_email_id": str(raw.id),
        }

    category = classification.primary_category
    outcome = gate_confidence(float(classification.confidence))
    mailboxes = mailboxes_for_raw(db, raw)
    outcome, promoted_rule = maybe_promote_gate(
        db,
        outcome=outcome,
        category=category,
        confidence=float(classification.confidence),
        mailboxes=mailboxes,
    )

    extraction: ExtractionResult | None = None
    if category not in IGNORE_CATEGORIES:
        try:
            extraction = ai.extract(email_ctx, category)
        except Exception as exc:
            # Keep classification; create without field details when gate still allows.
            # Invalid extract JSON alone must not produce a bad write — omit fields.
            logger.warning("extract failed for %s: %s", raw.id, exc)
            extraction = None

    # Force reclassify of an already-linked object: update in place (do not create a second BO).
    # Runs before ignore early-exit so PERSONAL/IRRELEVANT updates BO fields then marks ignored.
    if force and raw.object_id is not None:
        existing_obj = db.get(BusinessObject, raw.object_id)
        if existing_obj is not None:
            return _update_existing_object(
                db,
                raw,
                existing_obj,
                classification,
                extraction,
                outcome,
                field_threshold,
                ai,
                entity,
                promoted_rule=promoted_rule,
            )

    if category in IGNORE_CATEGORIES:
        raw.processing_state = "ignored"
        raw.triage_state = TriageState.rejected
        _write_ai_extractions(
            db,
            object_id=None,
            activity_id=None,
            classification=classification,
            extraction=None,
        )
        db.commit()
        return {
            "status": "ignored",
            "category": category,
            "raw_email_id": str(raw.id),
            "gate": GateOutcome.pre_confirmed.value,
        }

    # Same email thread → same business object (docs/01). Do not require the
    # classifier to flag follow-up/reply — that caused split objects on RFQ threads.
    existing = _find_thread_object(db, raw)
    if existing is not None:
        return _attach_to_existing(
            db,
            raw,
            existing,
            classification,
            extraction,
            outcome,
            field_threshold,
            ai,
            promoted_rule=promoted_rule,
        )

    object_type_str = CATEGORY_TO_OBJECT_TYPE.get(category)
    if outcome == GateOutcome.needs_review or object_type_str is None or category == "UNKNOWN":
        # Force path with existing object already handled above.
        raw.processing_state = "review"
        raw.triage_state = TriageState.needs_review
        _write_ai_extractions(
            db,
            object_id=raw.object_id,
            activity_id=None,
            classification=classification,
            extraction=extraction,
        )
        db.commit()
        return {
            "status": "needs_review",
            "gate": outcome.value,
            "category": category,
            "confidence": classification.confidence,
            "raw_email_id": str(raw.id),
            "object_id": str(raw.object_id) if raw.object_id else None,
        }

    # Serialize create for this conversation so concurrent workers cannot open a
    # second BO for the same (mailbox, gmail_thread_id) / email_thread (docs/06).
    from app.services.conversation_dedupe import lock_conversation_creates

    if lock_conversation_creates(db, raw):
        existing = _find_thread_object(db, raw)
        if existing is not None:
            return _attach_to_existing(
                db,
                raw,
                existing,
                classification,
                extraction,
                outcome,
                field_threshold,
                ai,
                promoted_rule=promoted_rule,
            )

    object_type = ObjectType(object_type_str)
    title, details, due_at, due_inferred, priority, next_action, summary, est_value = (
        _materialize_from_extraction(raw, extraction, field_threshold)
    )

    summary_family = None
    try:
        summary_family = resolve_summary_family(category)
    except ValueError:
        summary_family = None
    obj = create_business_object(
        db,
        object_type=object_type,
        title=title,
        description=summary,
        owner_id=None,
        organization_id=entity.organization_id,
        priority=priority,
        status=UniversalStatus.triage,
        next_action=next_action,
        due_at=due_at,
        source_type=SourceType.gmail,
        source_ref=str(raw.id),
        details=details,
        ai_confidence=Decimal(str(round(float(classification.confidence), 3))),
        ai_summary=summary,
        primary_category=category,
        summary_family=summary_family,
    )
    if entity.contact_id:
        obj.primary_contact_id = entity.contact_id
    obj.due_is_inferred = due_inferred
    if est_value is not None:
        obj.estimated_value = est_value
    _apply_classification_fields(db, obj, classification)

    apply_routing_rule(db, obj, raw, object_type)
    from app.services.owner_assignment import apply_owner_assignment_rule

    apply_owner_assignment_rule(db, obj)

    activity = Activity(
        object_id=obj.id,
        activity_type=ActivityType.email_received,
        source_type_val=SourceType.gmail,
        source_ref=str(raw.id),
        occurred_at=raw.received_at or datetime.now(timezone.utc),
        description=f"Email received: {raw.subject or '(no subject)'}",
        original_text=raw.body_text,
        attachments=[str(i) for i in document_ids_from_attachments(raw.attachments)],
        ai_interpretation={
            "classification": classification.model_dump(mode="json"),
            "extraction": extraction.model_dump(mode="json") if extraction else None,
            **_gate_fields(outcome, promoted_rule),
            "entity_resolution": {
                "organization_id": str(entity.organization_id) if entity.organization_id else None,
                "contact_id": str(entity.contact_id) if entity.contact_id else None,
                "match_method": entity.match_method,
                "suggestions": [
                    {"kind": s.kind, "id": str(s.id), "label": s.label, "score": s.score}
                    for s in entity.suggestions
                ],
            },
        },
    )
    db.add(activity)
    db.flush()

    _write_ai_extractions(
        db,
        object_id=obj.id,
        activity_id=activity.id,
        classification=classification,
        extraction=extraction,
    )

    raw.object_id = obj.id
    link_documents_for_raw_email(db, raw)
    raw.processing_state = "classified"
    raw.triage_state = TriageState.pending

    maybe_detect_quotation_sent_from_email(db, obj, raw)
    handle_external_reply_after_quote(db, obj, raw)

    _run_and_apply_summary(
        db,
        ai=ai,
        obj=obj,
        activity=activity,
        classification=classification,
        extraction=extraction,
        raw=raw,
        prior_description=summary,
    )

    db.commit()
    return {
        "status": "ok",
        "gate": outcome.value,
        "gate_promoted_by_rule": rule_id_str(promoted_rule),
        "category": category,
        "confidence": classification.confidence,
        "raw_email_id": str(raw.id),
        "object_id": str(obj.id),
        "object_code": obj.code,
        "triage_state": raw.triage_state.value,
    }


def apply_routing_rule(
    db: Session,
    obj: BusinessObject,
    raw: RawEmail,
    object_type: ObjectType,
) -> RoutingRule | None:
    """Apply first matching active routing_rule (type / domain / keywords)."""
    rules = (
        db.execute(select(RoutingRule).where(RoutingRule.is_active.is_(True)).order_by(RoutingRule.created_at))
        .scalars()
        .all()
    )
    domain = None
    if raw.from_email and "@" in raw.from_email:
        domain = raw.from_email.rsplit("@", 1)[-1].lower().strip(">").strip()

    blob = f"{raw.subject or ''} {raw.body_text or ''}".lower()

    for rule in rules:
        if rule.match_type is not None and rule.match_type != object_type:
            continue
        if rule.match_domain and domain and rule.match_domain.lower() != domain:
            continue
        if rule.match_domain and not domain:
            continue
        keywords = rule.match_keywords or []
        if keywords:
            if not any(str(k).lower() in blob for k in keywords):
                continue
        if rule.set_owner_id:
            obj.owner_id = rule.set_owner_id
        if rule.set_team_id:
            obj.team_id = rule.set_team_id
        if rule.set_priority:
            obj.priority = rule.set_priority
        return rule
    return None


def _classification_deadline_as_date(value: date | str | None) -> date | None:
    if value is None:
        return None
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    text = str(value).strip()
    if len(text) >= 10:
        try:
            return date.fromisoformat(text[:10])
        except ValueError:
            return None
    return None


def _entity_name_is_manual(db: Session, object_id: uuid.UUID) -> bool:
    rows = (
        db.execute(
            select(Activity.ai_interpretation)
            .where(
                Activity.object_id == object_id,
                Activity.ai_interpretation.is_not(None),
            )
            .order_by(Activity.occurred_at.desc())
            .limit(50)
        )
        .scalars()
        .all()
    )
    for interp in rows:
        if isinstance(interp, dict) and interp.get("party_company_manual"):
            return True
    return False


def _apply_classification_fields(
    db: Session, obj: BusinessObject, classification: ClassificationResult
) -> None:
    obj.business_intent = classification.business_intent
    obj.action_required = bool(classification.action_required)
    obj.urgency = classification.urgency
    obj.classification_deadline = _classification_deadline_as_date(classification.deadline)
    obj.customer_or_supplier = classification.customer_or_supplier
    # Preserve a human-edited company name over classifier guesses.
    if not _entity_name_is_manual(db, obj.id):
        obj.entity_name = classification.entity_name
    obj.classifier_version = classification.classifier_version or CLASSIFIER_VERSION
    obj.classified_at = datetime.now(timezone.utc)
    obj.ai_confidence = Decimal(str(round(float(classification.confidence), 3)))
    category = (classification.primary_category or "").strip().upper().replace(" ", "_")
    # Do not clobber a known category with UNKNOWN on thread replies / weak reclassifies.
    if category and category != "FOLLOW_UP":
        if category == "UNKNOWN" and obj.primary_category:
            pass
        else:
            obj.primary_category = category
            try:
                obj.summary_family = resolve_summary_family(category)
            except ValueError:
                obj.summary_family = None


def _build_thread_context(
    *,
    obj: BusinessObject,
    classification: ClassificationResult,
    extraction: ExtractionResult | None,
    raw: RawEmail,
) -> ThreadContext:
    return ThreadContext(
        object_code=obj.code,
        title=obj.title,
        object_type=obj.object_type.value,
        status=obj.status.value,
        ai_summary=obj.ai_summary,
        primary_category=classification.primary_category,
        classification=classification.model_dump(mode="json"),
        extraction=extraction.model_dump(mode="json") if extraction else {},
        object_fields={
            "owner_id": str(obj.owner_id) if obj.owner_id else None,
            "priority": obj.priority.value if obj.priority else None,
            "due_at": obj.due_at.isoformat() if obj.due_at else None,
            "next_action": obj.next_action,
            "estimated_value": float(obj.estimated_value) if obj.estimated_value is not None else None,
            "entity_name": obj.entity_name,
            "business_intent": obj.business_intent,
            "urgency": obj.urgency,
            "action_required": obj.action_required,
        },
        messages=[
            {
                "date": raw.received_at.isoformat() if raw.received_at else None,
                "from_email": raw.from_email,
                "subject": raw.subject,
                "body": (body_text_for_ai(raw.body_text) or "")[:4000],
            }
        ],
        recent_activities=["email_received"],
        email_snippets=[
            f"From: {raw.from_email}\nSubject: {raw.subject}\n"
            f"{(body_text_for_ai(raw.body_text) or '')[:3000]}"
        ],
    )


def _map_commitment_party(party: str) -> CommitmentParty | None:
    key = (party or "").strip().lower()
    if key == "vps":
        return CommitmentParty.vps
    if key == "customer":
        return CommitmentParty.customer
    if key == "supplier":
        return CommitmentParty.supplier
    return None  # OTHER — keep on activity JSON only


def _apply_thread_summary(
    db: Session,
    *,
    obj: BusinessObject,
    activity: Activity,
    summary: ThreadSummaryResult,
    prior_description: str | None = None,
) -> None:
    obj.ai_summary = summary.summary.strip()
    if not obj.description or (prior_description and obj.description == prior_description):
        obj.description = obj.ai_summary

    # Do not clobber human-set load-bearing fields.
    if summary.next_action and not (obj.next_action and obj.next_action.strip()):
        obj.next_action = summary.next_action
    if summary.important_deadline and obj.due_at is None:
        d = _classification_deadline_as_date(summary.important_deadline)
        if d:
            obj.due_at = datetime(d.year, d.month, d.day, tzinfo=timezone.utc)
            obj.due_is_inferred = True

    interp = dict(activity.ai_interpretation or {})
    interp["thread_summary"] = summary.model_dump(mode="json")
    activity.ai_interpretation = interp

    for c in summary.commitments or []:
        party = _map_commitment_party(c.party)
        if party is None or not c.commitment:
            continue
        due = None
        d = _classification_deadline_as_date(c.deadline)
        if d:
            due = datetime(d.year, d.month, d.day, tzinfo=timezone.utc)
        db.add(
            Commitment(
                object_id=obj.id,
                party=party,
                text=c.commitment,
                due_at=due,
                source_activity_id=activity.id,
            )
        )


def _run_and_apply_summary(
    db: Session,
    *,
    ai: AIService,
    obj: BusinessObject,
    activity: Activity,
    classification: ClassificationResult,
    extraction: ExtractionResult | None,
    raw: RawEmail,
    prior_description: str | None = None,
) -> None:
    try:
        thread_summary = ai.summarize(
            _build_thread_context(
                obj=obj,
                classification=classification,
                extraction=extraction,
                raw=raw,
            )
        )
        if thread_summary and thread_summary.summary:
            _apply_thread_summary(
                db,
                obj=obj,
                activity=activity,
                summary=thread_summary,
                prior_description=prior_description,
            )
    except Exception as exc:
        logger.warning("summarize failed for %s: %s", obj.code, exc)


def _update_existing_object(
    db: Session,
    raw: RawEmail,
    obj: BusinessObject,
    classification: ClassificationResult,
    extraction: ExtractionResult | None,
    outcome: GateOutcome,
    field_threshold: float,
    ai: AIService,
    entity: Any,
    *,
    promoted_rule: Any | None = None,
) -> dict[str, Any]:
    """Force reclassify: update BO + activity in place; do not create a second object."""
    category = classification.primary_category
    object_type_str = CATEGORY_TO_OBJECT_TYPE.get(category)
    title, details, due_at, due_inferred, priority, next_action, summary, est_value = (
        _materialize_from_extraction(raw, extraction, field_threshold)
    )

    if object_type_str and outcome != GateOutcome.needs_review and category != "UNKNOWN":
        new_type = ObjectType(object_type_str)
        # Align engine type with classification (keep object code). Historical
        # reclassify left type stale, which broke Quotations actions like
        # "Mark quotation sent" on INF-* rows labelled RFQ/INQUIRY.
        if obj.object_type != new_type:
            previous = obj.object_type
            details_cls = DETAILS_CLS[new_type]
            if db.get(details_cls, obj.id) is None:
                db.add(details_cls(object_id=obj.id))
            obj.object_type = new_type
            write_audit(
                db,
                entity="business_object",
                entity_id=obj.id,
                field="object_type",
                old=previous.value,
                new=new_type.value,
                reason="reclassify",
            )
        if title:
            obj.title = title
        if summary:
            obj.description = summary
        if not obj.next_action and next_action:
            obj.next_action = next_action
        if obj.due_at is None and due_at is not None:
            obj.due_at = due_at
            obj.due_is_inferred = due_inferred
        if est_value is not None and obj.estimated_value is None:
            obj.estimated_value = est_value
        if entity.organization_id and obj.organization_id is None:
            obj.organization_id = entity.organization_id
        if entity.contact_id and obj.primary_contact_id is None:
            obj.primary_contact_id = entity.contact_id

    _apply_classification_fields(db, obj, classification)

    activity = Activity(
        object_id=obj.id,
        activity_type=ActivityType.ai_action,
        source_type_val=SourceType.system,
        source_ref=str(raw.id),
        description=f"Reclassified: {category}",
        original_text=raw.body_text,
        ai_interpretation={
            "classification": classification.model_dump(mode="json"),
            "extraction": extraction.model_dump(mode="json") if extraction else None,
            **_gate_fields(outcome, promoted_rule),
            "reclassify": True,
        },
    )
    db.add(activity)
    db.flush()
    _write_ai_extractions(
        db,
        object_id=obj.id,
        activity_id=activity.id,
        classification=classification,
        extraction=extraction,
    )

    if category in IGNORE_CATEGORIES:
        raw.processing_state = "ignored"
        raw.triage_state = TriageState.rejected
    elif outcome == GateOutcome.needs_review or object_type_str is None or category == "UNKNOWN":
        raw.processing_state = "review"
        raw.triage_state = TriageState.needs_review
    else:
        raw.processing_state = "classified"
        raw.triage_state = TriageState.pending
        _run_and_apply_summary(
            db,
            ai=ai,
            obj=obj,
            activity=activity,
            classification=classification,
            extraction=extraction,
            raw=raw,
            prior_description=summary,
        )

    raw.object_id = obj.id
    link_documents_for_raw_email(db, raw)
    db.commit()
    return {
        "status": "updated",
        "gate": outcome.value,
        "gate_promoted_by_rule": rule_id_str(promoted_rule),
        "category": category,
        "confidence": classification.confidence,
        "raw_email_id": str(raw.id),
        "object_id": str(obj.id),
        "object_code": obj.code,
        "triage_state": raw.triage_state.value,
    }


def _attach_to_existing(
    db: Session,
    raw: RawEmail,
    obj: BusinessObject,
    classification: ClassificationResult,
    extraction: ExtractionResult | None,
    outcome: GateOutcome,
    field_threshold: float,
    ai: AIService | None = None,
    *,
    promoted_rule: Any | None = None,
) -> dict[str, Any]:
    follow_tag = bool(classification.is_follow_up)
    interp: dict[str, Any] = {
        "classification": classification.model_dump(mode="json"),
        "extraction": extraction.model_dump(mode="json") if extraction else None,
        **_gate_fields(outcome, promoted_rule),
        "linked_as": "thread_reply",
    }
    if follow_tag:
        interp["linked_as"] = "follow_up"
        interp["tags"] = ["follow_up"]

    activity = Activity(
        object_id=obj.id,
        activity_type=ActivityType.email_received,
        source_type_val=SourceType.gmail,
        source_ref=str(raw.id),
        occurred_at=raw.received_at or datetime.now(timezone.utc),
        description=(
            f"Follow-up email: {raw.subject or '(no subject)'}"
            if follow_tag
            else f"Thread email: {raw.subject or '(no subject)'}"
        ),
        original_text=raw.body_text,
        attachments=[str(i) for i in document_ids_from_attachments(raw.attachments)],
        ai_interpretation=interp,
    )
    db.add(activity)
    db.flush()
    _write_ai_extractions(
        db,
        object_id=obj.id,
        activity_id=activity.id,
        classification=classification,
        extraction=extraction,
    )
    _apply_classification_fields(db, obj, classification)
    raw.object_id = obj.id
    link_documents_for_raw_email(db, raw)
    raw.processing_state = "linked"
    raw.triage_state = (
        TriageState.needs_review if outcome == GateOutcome.needs_review else TriageState.pending
    )

    maybe_detect_quotation_sent_from_email(db, obj, raw)
    handle_external_reply_after_quote(db, obj, raw)

    if ai is not None:
        _run_and_apply_summary(
            db,
            ai=ai,
            obj=obj,
            activity=activity,
            classification=classification,
            extraction=extraction,
            raw=raw,
        )
    db.commit()
    return {
        "status": "linked",
        "gate": outcome.value,
        "raw_email_id": str(raw.id),
        "object_id": str(obj.id),
        "object_code": obj.code,
    }


def _find_thread_object(db: Session, raw: RawEmail) -> BusinessObject | None:
    """Find an existing BO for this conversation (RFC / Gmail / near-duplicate).

    Same Gmail threadId (mailbox-local) must not create a second object when the
    sender resends/edits without In-Reply-To (docs/01, docs/06). Soft create-gate
    also attaches near-duplicates (same from + distinctive subject + body fingerprint).
    """
    from app.models.activity import RawEmailMailbox
    from app.services.conversation_dedupe import find_near_duplicate_object

    if raw.thread_id is not None:
        sibling = db.execute(
            select(RawEmail)
            .where(
                RawEmail.thread_id == raw.thread_id,
                RawEmail.object_id.is_not(None),
                RawEmail.id != raw.id,
            )
            .order_by(RawEmail.received_at.asc().nulls_last())
            .limit(1)
        ).scalar_one_or_none()
        if sibling and sibling.object_id:
            return db.get(BusinessObject, sibling.object_id)

    gmail_thread_ids = list(
        db.execute(
            select(RawEmailMailbox.gmail_thread_id).where(
                RawEmailMailbox.raw_email_id == raw.id,
                RawEmailMailbox.gmail_thread_id.is_not(None),
            )
        )
        .scalars()
        .all()
    )
    if gmail_thread_ids:
        sibling = db.execute(
            select(RawEmail)
            .join(RawEmailMailbox, RawEmailMailbox.raw_email_id == RawEmail.id)
            .where(
                RawEmailMailbox.gmail_thread_id.in_(gmail_thread_ids),
                RawEmail.object_id.is_not(None),
                RawEmail.id != raw.id,
            )
            .order_by(RawEmail.received_at.asc().nulls_last())
            .limit(1)
        ).scalar_one_or_none()
        if sibling and sibling.object_id:
            return db.get(BusinessObject, sibling.object_id)

    # Google Calendar: each invitee gets a unique Message-ID + personalized body.
    from app.services.conversation_dedupe import find_calendar_invite_object

    calendar_hit = find_calendar_invite_object(db, raw)
    if calendar_hit is not None:
        return calendar_hit

    # Soft create-gate: near-duplicate (from + subject + body fingerprint).
    near = find_near_duplicate_object(db, raw)
    if near is not None:
        return near

    # Reply / subject coalescing: "Re: PO for Hinges" → existing "PO for Hinges" object
    # even when RFC/Gmail thread ids differ (different parties, forwarded chains).
    from app.services.conversation_dedupe import find_subject_thread_object

    return find_subject_thread_object(db, raw)


def _build_email_context(raw: RawEmail, entity: Any) -> EmailContext:
    attachment_names: list[str] = []
    for att in raw.attachments or []:
        if isinstance(att, dict):
            name = att.get("filename") or att.get("name")
            if name:
                attachment_names.append(str(name))
        elif isinstance(att, str):
            attachment_names.append(att)
    org_hint = None
    contact_hint = None
    # Hints only when unresolved — avoid biasing the model when masters already matched
    if entity is not None and entity.organization_id is None and entity.suggestions:
        org_sugs = [s for s in entity.suggestions if s.kind == "organization"]
        if org_sugs:
            org_hint = org_sugs[0].label
    if entity is not None and entity.contact_id is None and entity.suggestions:
        contact_sugs = [s for s in entity.suggestions if s.kind == "contact"]
        if contact_sugs:
            contact_hint = contact_sugs[0].label
    return EmailContext(
        raw_email_id=str(raw.id),
        subject=raw.subject,
        from_email=raw.from_email,
        to_emails=list(raw.to_emails or []),
        cc_emails=list(raw.cc_emails or []),
        body_text=body_text_for_ai(raw.body_text),
        received_at=raw.received_at,
        attachment_names=attachment_names,
        organization_hint=org_hint,
        contact_hint=contact_hint,
    )


def _materialize_from_extraction(
    raw: RawEmail,
    extraction: ExtractionResult | None,
    field_threshold: float,
) -> tuple[
    str,
    dict[str, Any],
    datetime | None,
    bool,
    Priority,
    str | None,
    str | None,
    Decimal | None,
]:
    title = (raw.subject or "").strip() or "Inbound email"
    details: dict[str, Any] = {}
    due_at: datetime | None = None
    due_inferred = False
    priority = Priority.medium
    next_action: str | None = None
    summary: str | None = None
    est_value: Decimal | None = None

    if extraction is None:
        return title, details, due_at, due_inferred, priority, next_action, summary, est_value

    conf = extraction.field_confidences or {}

    def ok(field: str) -> bool:
        return float(conf.get(field, 0.0)) >= field_threshold

    if extraction.summary_one_liner:
        summary = extraction.summary_one_liner
    if extraction.product_requested and ok("product_requested"):
        details["product_requested"] = extraction.product_requested
        if not raw.subject:
            title = extraction.product_requested
    if extraction.technical_requirements and ok("technical_requirements"):
        details["technical_requirements"] = extraction.technical_requirements
    if extraction.missing_information:
        details["missing_information"] = list(extraction.missing_information)
    if extraction.priority and ok("priority"):
        try:
            priority = Priority(extraction.priority)
        except ValueError:
            pass
    if extraction.deadline and extraction.deadline.value is not None and ok("deadline"):
        due_at = _coerce_datetime(extraction.deadline.value)
        due_inferred = not bool(extraction.deadline.explicit)
    if extraction.requested_actions:
        next_action = extraction.requested_actions[0]
    if extraction.estimated_value is not None and ok("estimated_value"):
        est_value = Decimal(str(extraction.estimated_value))
        details["quotation_value"] = est_value

    if not summary:
        summary = title
    return title, details, due_at, due_inferred, priority, next_action, summary, est_value


def _coerce_datetime(value: date | datetime | str) -> datetime | None:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day, tzinfo=timezone.utc)
    if isinstance(value, str):
        try:
            # date only
            if len(value) == 10:
                d = date.fromisoformat(value)
                return datetime(d.year, d.month, d.day, tzinfo=timezone.utc)
            return datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    return None


def _write_ai_extractions(
    db: Session,
    *,
    object_id: uuid.UUID | None,
    activity_id: uuid.UUID | None,
    classification: ClassificationResult,
    extraction: ExtractionResult | None,
) -> None:
    model_ref = classification.model_ref or (extraction.model_ref if extraction else None)
    rows = [
        AiExtraction(
            object_id=object_id,
            activity_id=activity_id,
            field="primary_category",
            value={"value": classification.primary_category},
            confidence=Decimal(str(round(float(classification.confidence), 3))),
            model_ref=model_ref,
        ),
        AiExtraction(
            object_id=object_id,
            activity_id=activity_id,
            field="classification_distribution",
            value={"distribution": [d.model_dump() for d in classification.distribution]},
            confidence=Decimal(str(round(float(classification.confidence), 3))),
            model_ref=model_ref,
        ),
        AiExtraction(
            object_id=object_id,
            activity_id=activity_id,
            field="business_intent",
            value={"value": classification.business_intent},
            confidence=Decimal(str(round(float(classification.confidence), 3))),
            model_ref=model_ref,
        ),
        AiExtraction(
            object_id=object_id,
            activity_id=activity_id,
            field="urgency",
            value={"value": classification.urgency},
            confidence=Decimal(str(round(float(classification.confidence), 3))),
            model_ref=model_ref,
        ),
        AiExtraction(
            object_id=object_id,
            activity_id=activity_id,
            field="action_required",
            value={"value": classification.action_required},
            confidence=Decimal(str(round(float(classification.confidence), 3))),
            model_ref=model_ref,
        ),
        AiExtraction(
            object_id=object_id,
            activity_id=activity_id,
            field="entity_name",
            value={"value": classification.entity_name},
            confidence=Decimal(str(round(float(classification.confidence), 3))),
            model_ref=model_ref,
        ),
        AiExtraction(
            object_id=object_id,
            activity_id=activity_id,
            field="customer_or_supplier",
            value={"value": classification.customer_or_supplier},
            confidence=Decimal(str(round(float(classification.confidence), 3))),
            model_ref=model_ref,
        ),
    ]
    if extraction:
        payload = extraction.model_dump(mode="json", exclude={"field_confidences", "model_ref", "extra_fields"})
        for field_name, value in payload.items():
            if value is None or value == [] or value == {}:
                continue
            conf = float((extraction.field_confidences or {}).get(field_name, classification.confidence))
            rows.append(
                AiExtraction(
                    object_id=object_id,
                    activity_id=activity_id,
                    field=field_name,
                    value={"value": value},
                    confidence=Decimal(str(round(conf, 3))),
                    model_ref=extraction.model_ref or model_ref,
                )
            )
        for k, v in (extraction.extra_fields or {}).items():
            conf = float((extraction.field_confidences or {}).get(k, 0.5))
            rows.append(
                AiExtraction(
                    object_id=object_id,
                    activity_id=activity_id,
                    field=k,
                    value={"value": v},
                    confidence=Decimal(str(round(conf, 3))),
                    model_ref=extraction.model_ref or model_ref,
                )
            )
    for row in rows:
        db.add(row)
