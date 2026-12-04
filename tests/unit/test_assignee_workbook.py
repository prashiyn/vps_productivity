"""Assignee Excel export / import round-trip."""

from __future__ import annotations

import io
import uuid
import zipfile
from datetime import datetime, timezone

from openpyxl import load_workbook
from sqlalchemy.orm import Session

from app.models.assignee import Assignee
from app.models.enums import ObjectType, UniversalStatus
from app.services.assignee_workbook import (
    build_all_assignee_zip,
    build_assignee_workbook,
    import_assignee_workbook,
)
from app.services.object_engine import create_business_object


def _assignee(db: Session, email: str) -> Assignee:
    a = Assignee(
        name=email.split("@")[0],
        email=email,
        source="manual",
        is_active=True,
    )
    db.add(a)
    db.flush()
    return a


def test_export_zip_and_import_due(db_session: Session, monkeypatch):
    from app.ai import service as ai_mod
    from app.ai.service import MockAIService

    monkeypatch.setattr(ai_mod, "get_ai_service", lambda: MockAIService())

    owner = _assignee(db_session, f"owner-{uuid.uuid4().hex[:8]}@vpstechnics.in")
    other = _assignee(db_session, f"other-{uuid.uuid4().hex[:8]}@vpstechnics.in")

    obj = create_business_object(
        db_session,
        object_type=ObjectType.rfq,
        title="Workbook RFQ cleaning",
        next_action="Prepare quote",
        owner_id=owner.id,
    )
    obj.due_at = datetime(2026, 10, 12, tzinfo=timezone.utc)
    # Other assignee owns something else — should not appear in owner's sheet
    create_business_object(
        db_session,
        object_type=ObjectType.task,
        title="Other task",
        next_action="Do it",
        owner_id=other.id,
    )
    done = create_business_object(
        db_session,
        object_type=ObjectType.rfq,
        title="Done RFQ",
        next_action="Done",
        owner_id=owner.id,
    )
    done.status = UniversalStatus.completed
    db_session.flush()

    payload = build_assignee_workbook(db_session, owner)
    wb = load_workbook(io.BytesIO(payload))
    ws = wb["My work"]
    codes = [ws.cell(r, 1).value for r in range(2, ws.max_row + 1)]
    assert obj.code in codes
    assert done.code not in codes

    zbytes, meta = build_all_assignee_zip(db_session)
    assert meta["file_count"] >= 1
    with zipfile.ZipFile(io.BytesIO(zbytes)) as zf:
        assert any(n.endswith(".xlsx") for n in zf.namelist())

    # Fill new_due + quoted_value + enrichment on the owner's row
    headers = {
        str(ws.cell(1, c).value).strip().lower(): c
        for c in range(1, ws.max_column + 1)
        if ws.cell(1, c).value
    }
    for r in range(2, ws.max_row + 1):
        if ws.cell(r, 1).value == obj.code:
            ws.cell(r, headers["new_due"]).value = "2026-10-15"
            ws.cell(r, headers["quoted_value"]).value = "25L"
            ws.cell(r, headers["enrichment"]).value = (
                "Called customer. next_action: Send revised quote. due: 2026-10-20."
            )
            break
    out = io.BytesIO()
    wb.save(out)

    summary = import_assignee_workbook(
        db_session,
        assignee=owner,
        content=out.getvalue(),
        user_id=None,
        user_email=owner.email,
    )
    db_session.flush()
    db_session.refresh(obj)

    assert summary["due_updated"] >= 1 or summary["enriched"] >= 1
    assert summary["value_updated"] >= 1
    assert obj.code in summary["updated_codes"]
    # Enrichment may also set due via parse — either new_due or enrichment due wins last
    assert obj.due_at is not None
    assert obj.due_at.date().isoformat() in {"2026-10-15", "2026-10-20"}
    assert obj.estimated_value is not None
    assert float(obj.estimated_value) == 2_500_000

    from app.models.details import RfqDetails

    details = db_session.get(RfqDetails, obj.id)
    assert details is not None
    assert details.quotation_value is not None
    assert float(details.quotation_value) == 2_500_000


def test_import_rejects_owner_mismatch(db_session: Session):
    owner = _assignee(db_session, f"own-{uuid.uuid4().hex[:8]}@vpstechnics.in")
    other = _assignee(db_session, f"oth-{uuid.uuid4().hex[:8]}@vpstechnics.in")
    obj = create_business_object(
        db_session,
        object_type=ObjectType.rfq,
        title="Mismatch",
        next_action="x",
        owner_id=owner.id,
    )
    db_session.flush()

    # Build workbook as owner, then try import under other
    payload = build_assignee_workbook(db_session, owner)
    wb = load_workbook(io.BytesIO(payload))
    ws = wb["My work"]
    headers = {
        str(ws.cell(1, c).value).strip().lower(): c
        for c in range(1, ws.max_column + 1)
        if ws.cell(1, c).value
    }
    for r in range(2, ws.max_row + 1):
        if ws.cell(r, 1).value == obj.code:
            ws.cell(r, headers["new_due"]).value = "2026-11-01"
    buf = io.BytesIO()
    wb.save(buf)

    summary = import_assignee_workbook(
        db_session,
        assignee=other,
        content=buf.getvalue(),
        user_id=None,
        user_email=other.email,
    )
    assert any(e.get("error") == "owner_mismatch" for e in summary["errors"])
