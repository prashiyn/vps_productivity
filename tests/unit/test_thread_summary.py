"""Unit tests for ThreadSummaryResult schema and prompt-input assembly (docs/09)."""

from datetime import date

import pytest
from pydantic import ValidationError

from app.ai.summary_families import build_summarizer_user_payload
from app.schemas.ai_contracts import ThreadContext, ThreadSummaryResult


def test_thread_summary_result_parses():
    result = ThreadSummaryResult.model_validate(
        {
            "summary": "Customer asked for a quote on a cleaning system.",
            "current_status": "Awaiting site dimensions from customer.",
            "waiting_for": {
                "party_waiting": "VPS",
                "waiting_on": "tank dimensions",
                "waiting_from": "customer",
            },
            "blocker": None,
            "next_action": "Follow up with Mr Rao for dimensions",
            "risk": "Quote may slip past customer deadline",
            "important_deadline": "2026-09-25",
            "commitments": [
                {
                    "party": "VPS",
                    "commitment": "Send quotation after dimensions",
                    "deadline": "2026-09-25",
                }
            ],
        }
    )
    assert result.important_deadline == date(2026, 9, 25)
    assert result.commitments[0].party == "VPS"
    assert result.waiting_for.party_waiting == "VPS"


def test_thread_summary_rejects_empty_summary():
    with pytest.raises(ValidationError):
        ThreadSummaryResult.model_validate({"summary": None})


def test_stale_deadline_assembly_marks_latest_message():
    """Prompt assembly must mark the latest message so the model can prefer new deadlines.

    Fixture: older mail (10 Sep deadline) vs latest mail (25 Sep deadline).
    This is a prompt-input unit test — no live LLM.
    """
    thread = ThreadContext(
        object_code="RFQ-0001",
        title="Cleaning system RFQ",
        object_type="rfq",
        status="triage",
        primary_category="RFQ",
        classification={
            "primary_category": "RFQ",
            "urgency": "HIGH",
            "deadline": "2026-09-10",
        },
        extraction={"product_requested": "parts washer"},
        object_fields={"due_at": "2026-09-10T00:00:00+00:00"},
        messages=[
            {
                "date": "2026-09-01",
                "from_email": "buyer@acme.com",
                "subject": "RFQ — please quote by 10 Sep",
                "body": "Need quotation by 10 September 2026.",
            },
            {
                "date": "2026-09-15",
                "from_email": "buyer@acme.com",
                "subject": "Re: RFQ — revised deadline 25 Sep",
                "body": "Please use 25 September 2026 as the new deadline.",
            },
        ],
    )
    payload = build_summarizer_user_payload(thread)
    assert "[LATEST MESSAGE]" in payload
    assert "25 September 2026" in payload
    assert "10 September 2026" in payload
    # Latest block appears after the earlier message
    latest_idx = payload.index("[LATEST MESSAGE]")
    first_idx = payload.index("[Message 1]")
    assert first_idx < latest_idx
    # Latest body is under the LATEST marker
    after_latest = payload[latest_idx:]
    assert "25 September 2026" in after_latest
    assert "CLASSIFICATION" in payload
    assert "EXTRACTION" in payload
