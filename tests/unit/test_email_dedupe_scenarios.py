"""Cross-mailbox de-dupe integration-style unit tests (no live Gmail)."""

from app.services.email_identity import (
    derive_rfc_thread_key,
    fallback_hash,
    normalize_message_id,
)


def test_same_message_id_normalizes_identically_across_mailboxes():
    a = normalize_message_id("<ABC@mail.gmail.com>")
    b = normalize_message_id("ABC@mail.gmail.com")
    c = normalize_message_id("<abc@mail.gmail.com>")
    assert a == b == c == "abc@mail.gmail.com"


def test_reply_shares_thread_key_via_in_reply_to():
    root = "root@example.com"
    reply_key = derive_rfc_thread_key(
        message_id="reply1@example.com",
        in_reply_to=f"<{root}>",
        references=f"<{root}>",
    )
    root_key = derive_rfc_thread_key(message_id=root, in_reply_to=None, references=None)
    # reply should include root; root key is the message itself
    assert root in reply_key or reply_key == normalize_message_id(root)
    assert normalize_message_id(root) in reply_key.split("|") or reply_key.startswith(
        normalize_message_id(root)
    )


def test_fallback_hash_stable():
    h1 = fallback_hash("a@b.com", "2026-01-01", "Subj", "Hello world body")
    h2 = fallback_hash("a@b.com", "2026-01-01", "Subj", "Hello world body")
    assert h1 == h2
    assert len(h1) == 64
