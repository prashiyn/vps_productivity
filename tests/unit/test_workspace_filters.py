"""Unit tests for workspace keyword DSL."""

from app.services.workspace_filters import parse_keyword_dsl, parse_workspace_filters


def test_keyword_or():
    assert parse_keyword_dsl("titan | jewelry") == [["titan"], ["jewelry"]]


def test_keyword_and():
    assert parse_keyword_dsl("titan + jewelry") == [["titan", "jewelry"]]


def test_keyword_mixed():
    assert parse_keyword_dsl("titan + oven | jewelry") == [["titan", "oven"], ["jewelry"]]


def test_keyword_empty():
    assert parse_keyword_dsl(None) == []
    assert parse_keyword_dsl("  ") == []
    assert parse_keyword_dsl(" | + ") == []


def test_parse_mailboxes_csv_and_list():
    f = parse_workspace_filters(mailbox=["a@x.com,b@x.com", "c@x.com"])
    assert f.mailboxes == ["a@x.com", "b@x.com", "c@x.com"]
