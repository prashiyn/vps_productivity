#!/usr/bin/env python3
"""Shadow-compare Jev vs the chat classifier on a labelled JSON sample.

Does not edit config and does not switch the confidence gate. Prints whether
Jev category accuracy on this sample is high enough to set
tasks.classify.provider: jev later.

Offline (recorded qwen/jev fields, no API calls):

  python scripts/shadow_jev_classify.py tests/fixtures/jev_labelled_sample.json --offline

Live (needs GROQ_API_KEY or current chat key, JEV_API_KEY, and AI_MOCK unset):

  python scripts/shadow_jev_classify.py sample.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.ai.jev_shadow import ShadowRow, evaluate_shadow  # noqa: E402
from app.schemas.ai_contracts import EmailContext  # noqa: E402


def _rows_offline(items: list[dict]) -> list[ShadowRow]:
    missing = [i.get("id") for i in items if not i.get("qwen") or not i.get("jev") or not i.get("gold")]
    if missing:
        raise SystemExit(f"offline rows need gold, qwen, and jev: {missing}")
    return [ShadowRow(gold=i["gold"], qwen=i["qwen"], jev=i["jev"]) for i in items]


def _rows_live(items: list[dict]) -> list[ShadowRow]:
    from app.ai.service import LiteLLMAIService
    from app.core.config import get_settings

    settings = get_settings()
    chat = LiteLLMAIService(settings)
    rows: list[ShadowRow] = []
    for item in items:
        email = EmailContext(
            raw_email_id=str(item.get("id") or ""),
            subject=item.get("subject"),
            from_email=item.get("from_email"),
            body_text=item.get("body_text"),
            to_emails=item.get("to_emails") or [],
        )
        # Force the chat path even if someone flipped provider in config.
        qwen = chat._classify_litellm(email)
        jev = chat._classify_jev(email)
        rows.append(
            ShadowRow(gold=item["gold"], qwen=qwen.primary_category, jev=jev.primary_category)
        )
        print(
            f"{item.get('id')}: gold={item['gold']} chat={qwen.primary_category} "
            f"jev={jev.primary_category} jev_conf={jev.confidence:.2f}"
        )
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sample", type=Path)
    parser.add_argument(
        "--offline",
        action="store_true",
        help="Use recorded qwen/jev labels in the file. No model calls.",
    )
    args = parser.parse_args()
    items = json.loads(args.sample.read_text(encoding="utf-8"))
    rows = _rows_offline(items) if args.offline else _rows_live(items)
    report = evaluate_shadow(rows)
    print(
        f"n={report.n} chat_accuracy={report.qwen_accuracy:.0%} "
        f"jev_accuracy={report.jev_accuracy:.0%} agreement={report.agreement:.0%}"
    )
    print(f"flip_gate={report.flip_gate}")
    print(report.reason)
    if report.flip_gate:
        print("Gate was NOT changed by this script. Edit config only if you accept the result.")


if __name__ == "__main__":
    main()
