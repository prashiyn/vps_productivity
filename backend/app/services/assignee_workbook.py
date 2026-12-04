"""Assignee Excel round-trip for pre-host bootstrap (export / import).

Export: one workbook per owner with open objects they own.
Import: match by ``code``, apply ``new_due`` and run AI enrichment on ``enrichment``.
"""

from __future__ import annotations

import io
import logging
import re
import zipfile
from datetime import date, datetime, timezone
from typing import Any
from uuid import UUID

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.activity import Activity
from app.models.assignee import Assignee
from app.models.business_object import BusinessObject
from app.models.enums import ActivityType, SourceType, UniversalStatus
from app.schemas.ai_contracts import EnrichmentResult, ObjectContext
from app.services.classification_label import classification_categories_for
from app.services.enrichment_apply import apply_enrichment_confirm, parse_datetime
from app.services.money_parse import parse_money_inr
from app.services.object_engine import change_due
from app.services.object_list_enrichment import enrich_many
from app.services.value_priority import set_quoted_value
from app.schemas.api import BusinessObjectOut

logger = logging.getLogger(__name__)

HEADERS = [
    "code",
    "title",
    "status",
    "priority",
    "next_action",
    "due_at",
    "new_due",
    "quoted_value",
    "enrichment",
    "organization",
    "category",
    "ai_summary",
]

_HEADER_FILL = PatternFill("solid", fgColor="E2E8F0")
_EDIT_FILL = PatternFill("solid", fgColor="FEF3C7")
_OPEN = BusinessObject.status.notin_(
    [UniversalStatus.completed, UniversalStatus.cancelled]
)


def _due_cell(value: datetime | None) -> str:
    if not value:
        return ""
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.date().isoformat()


def _safe_filename(label: str) -> str:
    cleaned = re.sub(r"[^\w.\-]+", "_", (label or "assignee").strip()) or "assignee"
    return cleaned[:80]


def open_owned_objects(db: Session, assignee_id: UUID) -> list[BusinessObject]:
    return list(
        db.execute(
            select(BusinessObject)
            .where(BusinessObject.owner_id == assignee_id, _OPEN)
            .order_by(BusinessObject.due_at.asc().nullslast(), BusinessObject.code.asc())
        ).scalars().all()
    )


def build_assignee_workbook(db: Session, assignee: Assignee) -> bytes:
    """Return .xlsx bytes for one assignee's open owned objects."""
    rows = open_owned_objects(db, assignee.id)
    categories = classification_categories_for(db, [r.id for r in rows])
    outs = enrich_many(
        db,
        rows,
        [BusinessObjectOut.model_validate(r) for r in rows],
    )
    by_id = {o.id: o for o in outs}

    wb = Workbook()
    ws = wb.active
    ws.title = "My work"
    ws.append(HEADERS)
    for col, name in enumerate(HEADERS, start=1):
        cell = ws.cell(1, col)
        cell.font = Font(bold=True)
        cell.fill = (
            _EDIT_FILL
            if name in {"new_due", "quoted_value", "enrichment", "next_action"}
            else _HEADER_FILL
        )

    for obj in rows:
        out = by_id.get(obj.id)
        org = (out.party_company if out else None) or obj.entity_name or ""
        summary = (obj.ai_summary or "")[:500]
        quoted = (
            float(obj.estimated_value)
            if obj.estimated_value is not None
            else ""
        )
        ws.append(
            [
                obj.code,
                obj.title,
                obj.status.value if hasattr(obj.status, "value") else str(obj.status),
                obj.priority.value if hasattr(obj.priority, "value") else str(obj.priority),
                obj.next_action or "",
                _due_cell(obj.due_at),
                "",  # new_due — assignee fills
                quoted,  # quoted_value — current or blank; assignee may edit
                "",  # enrichment — assignee fills
                org,
                categories.get(obj.id) or "",
                summary,
            ]
        )

    # Instructions sheet
    info = wb.create_sheet("Instructions", 0)
    info["A1"] = "VPS Work Control Tower — assignee workbook"
    info["A1"].font = Font(bold=True, size=14)
    lines = [
        f"Assignee: {assignee.label or assignee.name} <{assignee.email}>",
        "Edit only yellow columns: next_action, new_due (YYYY-MM-DD), quoted_value, enrichment.",
        "Leave new_due / quoted_value / enrichment blank to skip that field.",
        "quoted_value: plain number, commas (25,00,000), or 15L / 2.8Cr / 2.8 Crores.",
        "Quoted value sets estimated_value (and RFQ quotation_value) and may update priority.",
        "Do not change the code column — it is the match key on upload.",
        "Upload this file in Admin → Assignee workbooks (select this assignee).",
        "Enrichment text is processed like a Thread note (AI propose + auto-apply).",
    ]
    for i, line in enumerate(lines, start=3):
        info[f"A{i}"] = line
    info.column_dimensions["A"].width = 100

    for col in range(1, len(HEADERS) + 1):
        ws.column_dimensions[get_column_letter(col)].width = 18 if col < 9 else 28
    ws.column_dimensions["B"].width = 40
    ws.column_dimensions["I"].width = 48
    ws.column_dimensions["L"].width = 40

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def build_all_assignee_zip(db: Session) -> tuple[bytes, dict[str, Any]]:
    """ZIP of one xlsx per active assignee who owns ≥1 open object."""
    assignees = list(
        db.execute(
            select(Assignee).where(Assignee.is_active.is_(True)).order_by(Assignee.email.asc())
        ).scalars().all()
    )
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d")
    meta: dict[str, Any] = {"files": [], "assignees_skipped_empty": 0}
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for a in assignees:
            rows = open_owned_objects(db, a.id)
            if not rows:
                meta["assignees_skipped_empty"] += 1
                continue
            local = (a.email or a.name or "assignee").split("@")[0]
            name = f"WCT_{_safe_filename(local)}_{stamp}.xlsx"
            payload = build_assignee_workbook(db, a)
            zf.writestr(name, payload)
            meta["files"].append(
                {
                    "filename": name,
                    "assignee_id": str(a.id),
                    "email": a.email,
                    "rows": len(rows),
                }
            )
    meta["file_count"] = len(meta["files"])
    return buf.getvalue(), meta


def _header_map(ws) -> dict[str, int]:
    mapping: dict[str, int] = {}
    for col in range(1, ws.max_column + 1):
        raw = ws.cell(1, col).value
        if raw is None:
            continue
        key = str(raw).strip().lower()
        mapping[key] = col
    return mapping


def _cell(ws, row: int, col: int | None) -> str:
    if not col:
        return ""
    val = ws.cell(row, col).value
    if val is None:
        return ""
    if isinstance(val, datetime):
        return val.date().isoformat()
    if isinstance(val, date):
        return val.isoformat()
    return str(val).strip()


def _object_context(obj: BusinessObject) -> ObjectContext:
    return ObjectContext(
        object_code=obj.code,
        object_type=obj.object_type.value if hasattr(obj.object_type, "value") else str(obj.object_type),
        title=obj.title,
        organization_name=obj.entity_name,
        status=obj.status.value if hasattr(obj.status, "value") else str(obj.status),
        details={
            "priority": obj.priority.value if hasattr(obj.priority, "value") else str(obj.priority),
            "next_action": obj.next_action,
            "due_at": obj.due_at.isoformat() if obj.due_at else None,
        },
    )


def _run_enrichment_auto_apply(
    db: Session,
    obj: BusinessObject,
    text: str,
    *,
    user_id: UUID | None,
    user_email: str | None,
) -> dict[str, Any]:
    """Parse enrichment like Thread note, then immediately confirm-apply."""
    from app.ai.service import get_ai_service

    kind = "note"
    try:
        result = get_ai_service().parse_enrichment(_object_context(obj), text)
        if not isinstance(result, EnrichmentResult):
            result = EnrichmentResult.model_validate(result)
        data = result.model_dump(mode="json")
    except Exception as exc:
        logger.warning("workbook enrichment parse failed for %s: %s", obj.code, exc)
        data = {
            "activity_type": kind,
            "summary": text[:200],
            "field_updates": [],
            "suggested_tasks": [],
            "commitments": [],
        }

    activity = Activity(
        object_id=obj.id,
        user_id=user_id,
        activity_type=ActivityType.note,
        source_type_val=SourceType.manual,
        description=data.get("summary") or text[:240],
        original_text=text,
        ai_interpretation=data,
    )
    db.add(activity)
    db.flush()
    applied = apply_enrichment_confirm(
        db,
        obj,
        activity,
        user_id=user_id,
        user_email=user_email,
        apply_field_updates=True,
        apply_tasks=True,
        apply_commitments=True,
        selected_fields=None,
        refresh_summary=True,
    )
    return {"activity_id": str(activity.id), "applied": applied}


def import_assignee_workbook(
    db: Session,
    *,
    assignee: Assignee,
    content: bytes,
    user_id: UUID | None,
    user_email: str | None,
) -> dict[str, Any]:
    """Apply due / next_action / enrichment from one assignee workbook."""
    wb = load_workbook(io.BytesIO(content), data_only=True)
    # Prefer sheet named My work; else first data sheet that isn't Instructions
    ws = None
    for name in wb.sheetnames:
        if name.strip().lower() == "my work":
            ws = wb[name]
            break
    if ws is None:
        for name in wb.sheetnames:
            if name.strip().lower() != "instructions":
                ws = wb[name]
                break
    if ws is None:
        raise ValueError("No data sheet found in workbook")

    cols = _header_map(ws)
    if "code" not in cols:
        raise ValueError("Missing required column: code")

    summary: dict[str, Any] = {
        "assignee_id": str(assignee.id),
        "assignee_email": assignee.email,
        "rows_seen": 0,
        "skipped_unchanged": 0,
        "due_updated": 0,
        "next_action_updated": 0,
        "value_updated": 0,
        "priority_from_value": 0,
        "enriched": 0,
        "errors": [],
        "updated_codes": [],
    }

    # Accept quoted_value or legacy alias "value"
    value_col = cols.get("quoted_value") or cols.get("value")

    for row in range(2, ws.max_row + 1):
        code = _cell(ws, row, cols.get("code"))
        if not code:
            continue
        summary["rows_seen"] += 1
        new_due_raw = _cell(ws, row, cols.get("new_due"))
        enrichment = _cell(ws, row, cols.get("enrichment"))
        next_action_raw = _cell(ws, row, cols.get("next_action"))
        # Prefer raw cell for numeric Excel types
        value_raw = None
        if value_col:
            value_raw = ws.cell(row, value_col).value
            if value_raw is None or (isinstance(value_raw, str) and not value_raw.strip()):
                value_raw = None

        obj = db.execute(
            select(BusinessObject).where(BusinessObject.code == code)
        ).scalar_one_or_none()
        if obj is None:
            summary["errors"].append({"row": row, "code": code, "error": "not_found"})
            continue
        if obj.owner_id != assignee.id:
            summary["errors"].append(
                {"row": row, "code": code, "error": "owner_mismatch"}
            )
            continue

        changed = False
        try:
            if new_due_raw:
                parsed = parse_datetime(new_due_raw)
                if parsed is None:
                    summary["errors"].append(
                        {"row": row, "code": code, "error": "invalid_new_due"}
                    )
                else:
                    old_day = obj.due_at.date() if obj.due_at else None
                    if old_day != parsed.date():
                        change_due(db, obj, parsed, changed_by=user_id)
                        summary["due_updated"] += 1
                        changed = True

            if next_action_raw and next_action_raw != (obj.next_action or ""):
                from app.services import object_engine

                object_engine.update_load_bearing_field(
                    db,
                    obj,
                    "next_action",
                    next_action_raw,
                    changed_by=user_id,
                    reason="assignee_workbook",
                )
                summary["next_action_updated"] += 1
                changed = True

            if value_raw is not None:
                parsed_val = parse_money_inr(value_raw)
                if parsed_val is None:
                    summary["errors"].append(
                        {
                            "row": row,
                            "code": code,
                            "error": "invalid_quoted_value",
                            "raw": str(value_raw)[:80],
                        }
                    )
                else:
                    vr = set_quoted_value(
                        db,
                        obj,
                        parsed_val,
                        changed_by=user_id,
                        reason="assignee_workbook",
                    )
                    if vr.get("estimated_value") or vr.get("quotation_value"):
                        summary["value_updated"] += 1
                        changed = True
                    if vr.get("priority"):
                        summary["priority_from_value"] += 1
                        changed = True

            if enrichment:
                _run_enrichment_auto_apply(
                    db,
                    obj,
                    enrichment,
                    user_id=user_id,
                    user_email=user_email,
                )
                summary["enriched"] += 1
                changed = True

            if changed:
                summary["updated_codes"].append(code)
            else:
                summary["skipped_unchanged"] += 1
        except Exception as exc:
            logger.exception("workbook row failed code=%s", code)
            summary["errors"].append({"row": row, "code": code, "error": str(exc)})

    db.flush()
    return summary
