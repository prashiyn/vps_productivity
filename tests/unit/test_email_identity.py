"""Unit tests for RFC Message-ID normalization and thread keys."""

from __future__ import annotations

from app.services.email_identity import (
    derive_rfc_thread_key,
    fallback_hash,
    normalize_message_id,
    recover_original_message_id,
    resolve_rfc_message_id,
)


def test_normalize_message_id_strips_brackets_and_lowercases():
    assert normalize_message_id("<ABC@Example.COM>") == "abc@example.com"
    assert normalize_message_id("  XYZ@Host  ") == "xyz@host"
    assert normalize_message_id("") is None
    assert normalize_message_id(None) is None


def test_cross_mailbox_same_message_id_produces_one_canonical_key():
    """Same CC'd delivery in two mailboxes shares one normalized rfc_message_id."""
    from_mailbox_a = "<msg-001@corp.example>"
    from_mailbox_b = "MSG-001@Corp.Example"
    key_a = normalize_message_id(from_mailbox_a)
    key_b = normalize_message_id(from_mailbox_b)
    assert key_a == key_b == "msg-001@corp.example"


def test_derive_rfc_thread_key_uses_references_root():
    mid = "c@example.com"
    refs = "<a@example.com> <b@example.com>"
    key = derive_rfc_thread_key(mid, in_reply_to="<b@example.com>", references=refs)
    assert key == "a@example.com"


def test_derive_rfc_thread_key_falls_back_to_in_reply_to():
    key = derive_rfc_thread_key(
        "c@example.com",
        in_reply_to="<parent@example.com>",
        references=None,
    )
    assert key == "parent@example.com"


def test_derive_rfc_thread_key_falls_back_to_own_id():
    key = derive_rfc_thread_key("<solo@example.com>")
    assert key == "solo@example.com"


def test_reply_shares_thread_key_with_root():
    root_key = derive_rfc_thread_key("root@x.com")
    reply_key = derive_rfc_thread_key(
        "reply@x.com",
        in_reply_to="<root@x.com>",
        references="<root@x.com>",
    )
    assert root_key == reply_key == "root@x.com"


def test_recover_original_message_id_from_forward_headers():
    headers = {
        "message-id": "<forward-new@example.com>",
        "x-original-message-id": "<Original@Example.com>",
    }
    assert recover_original_message_id(headers) == "original@example.com"
    assert resolve_rfc_message_id(headers) == "original@example.com"

    headers2 = {
        "message-id": "<fwd@example.com>",
        "x-forwarded-message-id": "<orig-2@example.com>",
    }
    assert resolve_rfc_message_id(headers2) == "orig-2@example.com"


def test_fallback_hash_stable():
    a = fallback_hash("a@x.com", "Mon, 1 Jan 2026 00:00:00 +0000", "Hi", "body")
    b = fallback_hash("A@X.com", "Mon, 1 Jan 2026 00:00:00 +0000", "Hi", "body")
    assert a == b
    assert len(a) == 64


def test_extract_address_list_handles_comma_in_display_name():
    from app.services.email_identity import extract_address_list

    hdr = '"Sakthi, Siva (Oerlikon India)" <Siva.Sakthi@oerlikon.com>'
    assert extract_address_list(hdr) == ["siva.sakthi@oerlikon.com"]

    hdr2 = (
        '"EXTERNAL Kumar Nayan (ManpowerGroup Services India Pvt. Ltd, BidP1/HRL1)" '
        "<external.Nayan.Kumar@in.bosch.com>"
    )
    assert extract_address_list(hdr2) == ["external.nayan.kumar@in.bosch.com"]


def test_extract_address_list_drops_bare_names_and_undisclosed():
    from app.services.email_identity import extract_address_list

    assert extract_address_list("Sakthi, Siva") == []
    assert extract_address_list("undisclosed-recipients:;") == []
    assert extract_address_list("a@x.com, friend") == ["a@x.com"]


def test_recipients_from_raw_repairs_stored_display_names():
    from types import SimpleNamespace

    from app.services.email_identity import recipients_from_raw

    raw = SimpleNamespace(
        to_emails=["sakthi", "siva"],
        cc_emails=["service@vpstechnics.in"],
        raw_headers={
            "To": '"Sakthi, Siva (Oerlikon India)" <Siva.Sakthi@oerlikon.com>',
            "Cc": "Service <service@vpstechnics.in>",
        },
    )
    to_emails, cc_emails = recipients_from_raw(raw)
    assert to_emails == ["siva.sakthi@oerlikon.com"]
    assert cc_emails == ["service@vpstechnics.in"]
