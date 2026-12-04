"""Gmail-thread coalescing + duplicate BO merge (docs/06)."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.activity import (
    EmailThread,
    EmailThreadGmailRef,
    RawEmail,
    RawEmailMailbox,
)
from app.models.enums import ObjectType, UniversalStatus
from app.services.conversation_dedupe import (
    advisory_lock_objid,
    gmail_thread_sightings_for_raw,
    lock_conversation_creates,
)
from app.services.duplicate_merge import (
    choose_survivor,
    find_gmail_thread_duplicate_clusters,
    merge_cluster,
)
from app.services.ingest import _upsert_thread
from app.services.object_engine import create_business_object
from app.services.apply_extraction import _find_thread_object

_DOMAIN = "wct-dedupe-test.invalid"


def test_upsert_thread_reuses_existing_gmail_thread_mapping(db_session: Session):
    mailbox = f"a@{_DOMAIN}"
    gtid = f"gt-{uuid.uuid4().hex[:12]}"
    t1 = _upsert_thread(
        db_session,
        rfc_thread_key=f"mid-a-{uuid.uuid4().hex}@x",
        subject="Offer",
        received_at=datetime.now(timezone.utc),
        mailbox=mailbox,
        gmail_thread_id=gtid,
    )
    db_session.flush()
    t2 = _upsert_thread(
        db_session,
        rfc_thread_key=f"mid-b-{uuid.uuid4().hex}@x",  # new Message-ID, no In-Reply-To
        subject="Offer",
        received_at=datetime.now(timezone.utc) + timedelta(minutes=2),
        mailbox=mailbox,
        gmail_thread_id=gtid,
    )
    db_session.flush()
    assert t1.id == t2.id


def test_find_thread_object_via_gmail_thread_id(db_session: Session):
    mailbox = f"b@{_DOMAIN}"
    gtid = f"gt-{uuid.uuid4().hex[:12]}"
    thread = EmailThread(rfc_thread_key=f"rk-{uuid.uuid4().hex}", subject="Subj")
    db_session.add(thread)
    db_session.flush()
    db_session.add(
        EmailThreadGmailRef(thread_id=thread.id, mailbox=mailbox, gmail_thread_id=gtid)
    )

    obj = create_business_object(
        db_session, object_type=ObjectType.rfq, title="Offer", next_action="Quote"
    )
    db_session.flush()
    first = RawEmail(
        rfc_message_id=f"m1-{uuid.uuid4().hex}@mail",
        thread_id=thread.id,
        from_email=f"s@{_DOMAIN}",
        subject="Offer",
        processing_state="classified",
        object_id=obj.id,
        first_mailbox=mailbox,
    )
    db_session.add(first)
    db_session.flush()
    db_session.add(
        RawEmailMailbox(
            raw_email_id=first.id,
            mailbox=mailbox,
            gmail_message_id=f"gm1-{uuid.uuid4().hex[:8]}",
            gmail_thread_id=gtid,
        )
    )

    # Second message on a *different* RFC thread key but same Gmail thread
    thread2 = EmailThread(rfc_thread_key=f"rk2-{uuid.uuid4().hex}", subject="Offer")
    db_session.add(thread2)
    db_session.flush()
    second = RawEmail(
        rfc_message_id=f"m2-{uuid.uuid4().hex}@mail",
        thread_id=thread2.id,
        from_email=f"s@{_DOMAIN}",
        subject="Offer",
        processing_state="pending",
        first_mailbox=mailbox,
    )
    db_session.add(second)
    db_session.flush()
    db_session.add(
        RawEmailMailbox(
            raw_email_id=second.id,
            mailbox=mailbox,
            gmail_message_id=f"gm2-{uuid.uuid4().hex[:8]}",
            gmail_thread_id=gtid,
        )
    )
    db_session.flush()

    found = _find_thread_object(db_session, second)
    assert found is not None
    assert found.id == obj.id


def test_advisory_lock_objid_stable():
    a = advisory_lock_objid(0x57435447, "mbox\0thread")
    b = advisory_lock_objid(0x57435447, "mbox\0thread")
    c = advisory_lock_objid(0x57435447, "mbox\0other")
    assert a == b
    assert a != c
    assert -(2**31) <= a < 2**31


def test_lock_then_refind_attaches_same_gmail_thread(db_session: Session):
    """After create lock, a sibling still without object_id must see the first BO."""
    mailbox = f"lock@{_DOMAIN}"
    gtid = f"gt-{uuid.uuid4().hex[:12]}"
    thread = EmailThread(rfc_thread_key=f"rk-{uuid.uuid4().hex}", subject="PO")
    db_session.add(thread)
    db_session.flush()

    obj = create_business_object(
        db_session, object_type=ObjectType.rfq, title="PO", next_action="Ack"
    )
    db_session.flush()
    first = RawEmail(
        rfc_message_id=f"m1-{uuid.uuid4().hex}@mail",
        thread_id=thread.id,
        from_email=f"s@{_DOMAIN}",
        subject="PO",
        processing_state="classified",
        object_id=obj.id,
        first_mailbox=mailbox,
    )
    db_session.add(first)
    db_session.flush()
    db_session.add(
        RawEmailMailbox(
            raw_email_id=first.id,
            mailbox=mailbox,
            gmail_message_id=f"gm1-{uuid.uuid4().hex[:8]}",
            gmail_thread_id=gtid,
        )
    )

    second = RawEmail(
        rfc_message_id=f"m2-{uuid.uuid4().hex}@mail",
        thread_id=thread.id,
        from_email=f"s@{_DOMAIN}",
        subject="Re: PO",
        processing_state="pending",
        first_mailbox=mailbox,
    )
    db_session.add(second)
    db_session.flush()
    db_session.add(
        RawEmailMailbox(
            raw_email_id=second.id,
            mailbox=mailbox,
            gmail_message_id=f"gm2-{uuid.uuid4().hex[:8]}",
            gmail_thread_id=gtid,
        )
    )
    db_session.flush()

    assert gmail_thread_sightings_for_raw(db_session, second) == [(mailbox, gtid)]
    assert lock_conversation_creates(db_session, second) is True
    found = _find_thread_object(db_session, second)
    assert found is not None
    assert found.id == obj.id


def test_choose_survivor_prefers_rfq_over_information(db_session: Session):
    info = create_business_object(
        db_session, object_type=ObjectType.information, title="A"
    )
    rfq = create_business_object(db_session, object_type=ObjectType.rfq, title="B")
    db_session.flush()
    # Make info older so type rank still wins
    info.created_at = datetime.now(timezone.utc) - timedelta(hours=1)
    db_session.flush()
    assert choose_survivor([info, rfq]).id == rfq.id


def test_merge_cluster_repoints_raw_and_cancels_losers(db_session: Session):
    mailbox = f"c@{_DOMAIN}"
    gtid = f"gt-{uuid.uuid4().hex[:12]}"
    survivor = create_business_object(
        db_session, object_type=ObjectType.rfq, title="Keep"
    )
    loser = create_business_object(
        db_session, object_type=ObjectType.information, title="Dup"
    )
    db_session.flush()

    for obj in (survivor, loser):
        thread = EmailThread(rfc_thread_key=f"rk-{obj.code}", subject="Offer")
        db_session.add(thread)
        db_session.flush()
        raw = RawEmail(
            rfc_message_id=f"m-{obj.code}@mail",
            thread_id=thread.id,
            from_email=f"s@{_DOMAIN}",
            subject="Offer",
            processing_state="classified",
            object_id=obj.id,
            first_mailbox=mailbox,
        )
        db_session.add(raw)
        db_session.flush()
        db_session.add(
            RawEmailMailbox(
                raw_email_id=raw.id,
                mailbox=mailbox,
                gmail_message_id=f"gm-{obj.code}",
                gmail_thread_id=gtid,
            )
        )
    db_session.flush()

    clusters = find_gmail_thread_duplicate_clusters(db_session)
    match = [
        c
        for c in clusters
        if c.gmail_thread_id == gtid and set(c.object_ids) == {survivor.id, loser.id}
    ]
    assert match
    result = merge_cluster(db_session, match[0], dry_run=False)
    db_session.flush()
    assert result["status"] == "merged"
    assert result["survivor"] == survivor.code
    assert loser.code in result["losers"]
    db_session.refresh(loser)
    assert loser.status == UniversalStatus.cancelled
    survivor_raws = (
        db_session.execute(select(RawEmail).where(RawEmail.object_id == survivor.id))
        .scalars()
        .all()
    )
    assert len(survivor_raws) >= 2
