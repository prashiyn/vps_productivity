"""Manual tag clears must override legacy follow_up activity signals."""

from __future__ import annotations

from uuid import uuid4

from app.services.classification_label import _legacy_follow_up_flags


class _Result:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return self._rows


class _Db:
    def __init__(self, rows):
        self._rows = rows

    def execute(self, _stmt):
        return _Result(self._rows)


def test_manual_tag_set_clears_legacy_follow_up():
    oid = uuid4()
    rows = [
        (oid, {"linked_as": "follow_up", "tags": ["follow_up"]}),
        (
            oid,
            {
                "reason": "manual",
                "tags": ["po_won"],
                "tag_update": {"follow_up": False},
            },
        ),
    ]
    flagged = _legacy_follow_up_flags(_Db(rows), [oid])
    assert flagged.get(oid) is False


def test_manual_tag_set_can_keep_follow_up():
    oid = uuid4()
    rows = [(oid, {"reason": "manual", "tags": ["follow_up", "po_won"]})]
    flagged = _legacy_follow_up_flags(_Db(rows), [oid])
    assert flagged.get(oid) is True


def test_tag_update_false_clears_after_classifier_follow_up():
    oid = uuid4()
    rows = [
        (oid, {"classification": {"is_follow_up": True}}),
        (oid, {"tag_update": {"follow_up": False}, "reason": "manual_clear"}),
    ]
    flagged = _legacy_follow_up_flags(_Db(rows), [oid])
    assert flagged.get(oid) is False
