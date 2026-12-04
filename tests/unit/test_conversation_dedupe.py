"""Cross-mailbox bridge + near-duplicate soft create-gate."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.models.activity import EmailThread, RawEmail, RawEmailMailbox
from app.models.enums import ObjectType
from app.services.conversation_dedupe import (
    body_fingerprint,
    calendar_event_key,
    find_calendar_invite_object,
    find_cross_mailbox_bridge_thread,
    find_near_duplicate_object,
    find_subject_thread_object,
    is_distinctive_subject,
    normalize_subject,
)
from app.services.ingest import _upsert_thread
from app.services.object_engine import create_business_object

_DOMAIN = "wct-conv-dedupe.invalid"


def test_normalize_subject_strips_re_fwd():
    assert normalize_subject("Re: Offer for Active wash machine.") == (
        normalize_subject("Offer for Active wash machine.")
    )
    assert normalize_subject("FW: Re: Hello") == "hello"
    assert is_distinctive_subject("Offer for Active wash machine.")
    assert not is_distinctive_subject("enquiry")
    assert not is_distinctive_subject("FYI")
    assert not is_distinctive_subject("short")


def test_normalize_subject_strips_external_and_nested_re():
    assert normalize_subject("RE: [External]Re: SnO2 samples") == "sno2 samples"
    assert normalize_subject("Re: [External]Re: SnO2 samples") == "sno2 samples"
    assert normalize_subject("Automatic reply: [External]Re: SnO2 samples") == (
        "sno2 samples"
    )
    assert normalize_subject("[External] SnO2 samples") == "sno2 samples"


def test_normalize_subject_strips_google_calendar_invitee_tail():
    a = normalize_subject(
        "Invitation: Ultrasonic Cleaning Machine Requirements @ Wed Nov 4, 2026 3:30pm - 4:30pm (IST) (Prashanth Narayan)"
    )
    b = normalize_subject(
        "Invitation: Ultrasonic Cleaning Machine Requirements @ Wed Nov 4, 2026 3:30pm - 4:30pm (GMT+5:30) (Ajayanirudh S)"
    )
    c = normalize_subject(
        "Accepted: Ultrasonic Cleaning Machine Requirements @ Wed Nov 4, 2026 3:30pm - 4:30pm (IST) (Narayan Giri)"
    )
    assert a == b == c == "ultrasonic cleaning machine requirements"


def test_calendar_event_key_uses_meet_code():
    body = (
        "Ultrasonic Cleaning Machine Requirements\n"
        "Join with Google Meet\nhttps://meet.google.com/gue-pacx-pzp?hs=224&eid=PERSONAL\n"
    )
    assert calendar_event_key(subject="Invitation: X @ Wed", body_text=body) == (
        "meet:gue-pacx-pzp"
    )


def test_body_fingerprint_stable():
    body = "Dear Bansal ji,\n\nAs discussed, I have reviewed the reference documents " * 3
    other = "Completely different opening paragraph about a pump quotation today. " * 3
    assert body_fingerprint(body) == body_fingerprint(body)
    assert body_fingerprint(body) != body_fingerprint(other)


def test_cross_mailbox_bridge_reuses_sender_thread(db_session: Session):
    sender_mb = f"aithal@{_DOMAIN}"
    cc_mb = f"n.giri@{_DOMAIN}"
    now = datetime.now(timezone.utc)
    subject = "Offer for Active wash machine."
    from_email = f"aithal@{_DOMAIN}"

    t1 = _upsert_thread(
        db_session,
        rfc_thread_key=f"mid-sender-{uuid.uuid4().hex}@x",
        subject=subject,
        received_at=now,
        mailbox=sender_mb,
        gmail_thread_id=f"gt-sender-{uuid.uuid4().hex[:10]}",
        from_email=from_email,
    )
    db_session.flush()
    raw = RawEmail(
        rfc_message_id=f"m-sender-{uuid.uuid4().hex}@mail",
        thread_id=t1.id,
        from_email=from_email,
        subject=subject,
        body_text="Dear Bansal ji, As discussed, I have reviewed the reference documents. " * 4,
        received_at=now,
        processing_state="classified",
        first_mailbox=sender_mb,
    )
    db_session.add(raw)
    db_session.flush()
    db_session.add(
        RawEmailMailbox(
            raw_email_id=raw.id,
            mailbox=sender_mb,
            gmail_message_id=f"gm-{uuid.uuid4().hex[:8]}",
            gmail_thread_id=f"gt-sender-{uuid.uuid4().hex[:10]}",
        )
    )
    db_session.flush()

    bridged = find_cross_mailbox_bridge_thread(
        db_session,
        mailbox=cc_mb,
        from_email=from_email,
        subject=subject,
        received_at=now + timedelta(minutes=1),
    )
    assert bridged is not None
    assert bridged.id == t1.id

    t2 = _upsert_thread(
        db_session,
        rfc_thread_key=f"mid-cc-{uuid.uuid4().hex}@x",  # same delivery may share MID, but
        subject=subject,
        received_at=now + timedelta(minutes=1),
        mailbox=cc_mb,
        gmail_thread_id=f"gt-cc-{uuid.uuid4().hex[:10]}",  # different mailbox threadId
        from_email=from_email,
    )
    db_session.flush()
    assert t2.id == t1.id


def test_near_duplicate_soft_gate_attaches(db_session: Session):
    now = datetime.now(timezone.utc)
    from_email = f"aithal@{_DOMAIN}"
    subject = "Offer for Active wash machine."
    body = (
        "Dear Bansal ji,\n\nAs discussed, I have reviewed the reference documents, "
        "including the ECAP, TMSS handbook, and the key safety requirements.\n"
    ) * 2

    obj = create_business_object(
        db_session, object_type=ObjectType.rfq, title=subject, next_action="Quote"
    )
    db_session.flush()
    thread = EmailThread(rfc_thread_key=f"rk-{uuid.uuid4().hex}", subject=subject)
    db_session.add(thread)
    db_session.flush()
    recipients = ["sanjeev.bansal@tenneco.com", f"n.giri@{_DOMAIN}"]
    first = RawEmail(
        rfc_message_id=f"m1-{uuid.uuid4().hex}@mail",
        thread_id=thread.id,
        from_email=from_email,
        to_emails=recipients[:1],
        cc_emails=recipients[1:],
        subject=subject,
        body_text=body,
        received_at=now,
        processing_state="classified",
        object_id=obj.id,
    )
    db_session.add(first)
    db_session.flush()

    # Resend: new message-id, different RFC thread, same from/subj/body within window
    thread2 = EmailThread(rfc_thread_key=f"rk2-{uuid.uuid4().hex}", subject=subject)
    db_session.add(thread2)
    db_session.flush()
    second = RawEmail(
        rfc_message_id=f"m2-{uuid.uuid4().hex}@mail",
        thread_id=thread2.id,
        from_email=from_email,
        to_emails=recipients[:1],
        cc_emails=recipients[1:],
        subject=subject,
        body_text=body,
        received_at=now + timedelta(minutes=3),
        processing_state="pending",
    )
    db_session.add(second)
    db_session.flush()

    found = find_near_duplicate_object(db_session, second)
    assert found is not None
    assert found.id == obj.id


def test_near_duplicate_skips_generic_subject(db_session: Session):
    now = datetime.now(timezone.utc)
    from_email = f"purchase@{_DOMAIN}"
    body = "Please find the attached quotation for your review and confirmation. " * 3
    obj = create_business_object(
        db_session, object_type=ObjectType.information, title="enquiry"
    )
    db_session.flush()
    first = RawEmail(
        rfc_message_id=f"m1-{uuid.uuid4().hex}@mail",
        from_email=from_email,
        subject="enquiry",
        body_text=body,
        received_at=now,
        object_id=obj.id,
        processing_state="classified",
    )
    second = RawEmail(
        rfc_message_id=f"m2-{uuid.uuid4().hex}@mail",
        from_email=from_email,
        subject="enquiry",
        body_text=body,
        received_at=now + timedelta(minutes=2),
        processing_state="pending",
    )
    db_session.add_all([first, second])
    db_session.flush()
    assert find_near_duplicate_object(db_session, second) is None


def test_subject_thread_attaches_reply_with_different_from(db_session: Session):
    """Re: PO for Hinges links to parent even when supplier replies from another address."""
    now = datetime.now(timezone.utc)
    subject = "PO for Hinges"
    obj = create_business_object(
        db_session,
        object_type=ObjectType.purchase_order,
        title=subject,
        primary_category="PURCHASE_ORDER",
        summary_family="purchase_order",
    )
    db_session.flush()
    parent = RawEmail(
        rfc_message_id=f"m-po-{uuid.uuid4().hex}@mail",
        from_email=f"buyer@{_DOMAIN}",
        subject=subject,
        body_text="Please find attached our purchase orders for hinges.",
        received_at=now,
        object_id=obj.id,
        processing_state="classified",
    )
    reply = RawEmail(
        rfc_message_id=f"m-re-{uuid.uuid4().hex}@mail",
        from_email=f"supplier@{_DOMAIN}",
        subject=f"Re: {subject}",
        body_text="We acknowledge receipt of the POs and will confirm delivery.",
        received_at=now + timedelta(hours=1),
        processing_state="pending",
    )
    db_session.add_all([parent, reply])
    db_session.flush()
    found = find_subject_thread_object(db_session, reply)
    assert found is not None
    assert found.id == obj.id
    # Near-duplicate requires same from — must not steal this path.
    assert find_near_duplicate_object(db_session, reply) is None


def test_near_duplicate_skips_different_recipients(db_session: Session):
    """Mass template to different parties must not soft-gate together."""
    now = datetime.now(timezone.utc)
    from_email = f"accounts@{_DOMAIN}"
    subject = "Request for updated MSME certificate"
    body = (
        "Dear Sir/Madam,\n\nKindly share your updated MSME certificate at the earliest. "
        "This is required for our vendor compliance records.\n"
    ) * 2
    obj = create_business_object(
        db_session, object_type=ObjectType.information, title=subject
    )
    db_session.flush()
    first = RawEmail(
        rfc_message_id=f"m1-{uuid.uuid4().hex}@mail",
        from_email=from_email,
        to_emails=["vendor-a@example.com"],
        subject=subject,
        body_text=body,
        received_at=now,
        object_id=obj.id,
        processing_state="classified",
    )
    second = RawEmail(
        rfc_message_id=f"m2-{uuid.uuid4().hex}@mail",
        from_email=from_email,
        to_emails=["vendor-b@example.com"],
        subject=subject,
        body_text=body,
        received_at=now + timedelta(minutes=2),
        processing_state="pending",
    )
    db_session.add_all([first, second])
    db_session.flush()
    assert find_near_duplicate_object(db_session, second) is None


def test_calendar_invite_copies_coalesce_on_meet_code(db_session: Session):
    """Google Calendar unique Message-IDs + personalized bodies still share Meet room."""
    now = datetime.now(timezone.utc)
    organizer = f"n.giri@{_DOMAIN}"
    title = "Ultrasonic Cleaning Machine Requirements"
    meet = f"zzz-{uuid.uuid4().hex[:4]}-aaa"
    body_a = (
        f"{title}\nWednesday Nov 4, 2026\n"
        f"https://meet.google.com/{meet}?hs=224&eid=TOKEN_A\nOrganizer\n"
    )
    body_b = (
        f"{title}\nWednesday Nov 4, 2026\n"
        f"https://meet.google.com/{meet}?hs=224&eid=TOKEN_B\nOrganizer\n"
    )
    obj = create_business_object(
        db_session, object_type=ObjectType.meeting, title=title, next_action="Attend"
    )
    db_session.flush()
    first = RawEmail(
        rfc_message_id=f"calendar-{uuid.uuid4().hex}@google.com",
        from_email=organizer,
        to_emails=[f"prashanth@{_DOMAIN}"],
        subject=f"Invitation: {title} @ Wed Nov 4, 2026 3:30pm - 4:30pm (IST) (Prashanth)",
        body_text=body_a,
        received_at=now,
        object_id=obj.id,
        processing_state="classified",
        first_mailbox=f"prashanth@{_DOMAIN}",
    )
    second = RawEmail(
        rfc_message_id=f"calendar-{uuid.uuid4().hex}@google.com",
        from_email=organizer,
        to_emails=[f"aithal@{_DOMAIN}"],
        subject=f"Invitation: {title} @ Wed Nov 4, 2026 3:30pm - 4:30pm (IST) (aithal)",
        body_text=body_b,
        received_at=now + timedelta(seconds=2),
        processing_state="pending",
        first_mailbox=f"aithal@{_DOMAIN}",
    )
    accepted = RawEmail(
        rfc_message_id=f"calendar-{uuid.uuid4().hex}@google.com",
        from_email=f"prashanth@{_DOMAIN}",
        to_emails=[organizer],
        subject=f"Accepted: {title} @ Wed Nov 4, 2026 3:30pm - 4:30pm (IST) (Narayan)",
        body_text=body_a,
        received_at=now + timedelta(hours=1),
        processing_state="pending",
        first_mailbox=organizer,
    )
    db_session.add_all([first, second, accepted])
    db_session.flush()

    assert body_fingerprint(body_a) != body_fingerprint(body_b)
    assert find_near_duplicate_object(db_session, second) is None
    hit = find_calendar_invite_object(db_session, second)
    assert hit is not None and hit.id == obj.id
    rsvp = find_calendar_invite_object(db_session, accepted)
    assert rsvp is not None and rsvp.id == obj.id
    assert find_subject_thread_object(db_session, accepted) is not None
