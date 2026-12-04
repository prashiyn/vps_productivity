"""Merge duplicate business objects that split one email conversation.

Primary signal (docs/05–06): messages sharing a mailbox + gmail_thread_id are one
conversation and must map to one business_object.
"""

from __future__ import annotations

import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select, text, update
from sqlalchemy.orm import Session

from app.models.activity import (
    Activity,
    AiExtraction,
    Document,
    EmailThreadGmailRef,
    Notification,
    RawEmail,
)
from app.models.business_object import BusinessObject, ObjectPerson, ObjectRelationship
from app.models.enums import ActivityType, ObjectType, SourceType, UniversalStatus
from app.models.operator_label import BusinessObjectTag
from app.services.object_engine import write_audit

# Prefer keeping a real work item over an information stub when merging.
_TYPE_RANK = {
    ObjectType.rfq: 0,
    ObjectType.purchase_order: 1,
    ObjectType.service_request: 2,
    ObjectType.supplier_quote: 3,
    ObjectType.purchase: 4,
    ObjectType.finance_accounts: 5,
    ObjectType.engineering: 6,
    ObjectType.task: 7,
    ObjectType.meeting: 8,
    ObjectType.event: 9,
    ObjectType.information: 12,
}


@dataclass
class MergeCluster:
    mailbox: str
    gmail_thread_id: str
    object_ids: list[uuid.UUID]
    codes: list[str]
    survivor_id: uuid.UUID | None = None
    loser_ids: list[uuid.UUID] = field(default_factory=list)
    signal: str = "gmail_thread"  # gmail_thread | near_duplicate
    detail: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _type_rank(t: ObjectType | str) -> int:
    if isinstance(t, str):
        try:
            t = ObjectType(t)
        except ValueError:
            return 8
    return _TYPE_RANK.get(t, 8)


def choose_survivor(
    objs: list[BusinessObject],
    *,
    email_counts: dict[uuid.UUID, int] | None = None,
) -> BusinessObject:
    """Prefer the heavier conversation, then actionable type, owner, earliest create."""
    counts = email_counts or {}
    return sorted(
        objs,
        key=lambda o: (
            -int(counts.get(o.id, 0)),
            _type_rank(o.object_type),
            0 if o.owner_id else 1,
            o.created_at or datetime.min.replace(tzinfo=timezone.utc),
            o.code or "",
        ),
    )[0]


def find_gmail_thread_duplicate_clusters(
    db: Session, *, limit: int | None = None
) -> list[MergeCluster]:
    """Clusters where one (mailbox, gmail_thread_id) links to ≥2 business objects."""
    sql = """
    SELECT rem.mailbox, rem.gmail_thread_id,
           array_agg(DISTINCT re.object_id) AS object_ids,
           array_agg(DISTINCT bo.code ORDER BY bo.code) AS codes
    FROM raw_email_mailbox rem
    JOIN raw_email re ON re.id = rem.raw_email_id
    JOIN business_object bo ON bo.id = re.object_id
    WHERE rem.gmail_thread_id IS NOT NULL
      AND re.object_id IS NOT NULL
      AND bo.status NOT IN ('cancelled')
    GROUP BY rem.mailbox, rem.gmail_thread_id
    HAVING count(DISTINCT re.object_id) > 1
    ORDER BY count(DISTINCT re.object_id) DESC, rem.mailbox, rem.gmail_thread_id
    """
    if limit:
        sql += f" LIMIT {int(limit)}"
    rows = db.execute(text(sql)).mappings().all()
    clusters: list[MergeCluster] = []
    for r in rows:
        oids = [uuid.UUID(str(x)) for x in (r["object_ids"] or [])]
        clusters.append(
            MergeCluster(
                mailbox=r["mailbox"],
                gmail_thread_id=r["gmail_thread_id"],
                object_ids=oids,
                codes=list(r["codes"] or []),
            )
        )
    return clusters


def _repoint_children(db: Session, *, loser_id: uuid.UUID, survivor_id: uuid.UUID) -> dict[str, int]:
    counts: dict[str, int] = {}

    # raw_email
    res = db.execute(
        update(RawEmail)
        .where(RawEmail.object_id == loser_id)
        .values(object_id=survivor_id)
    )
    counts["raw_email"] = res.rowcount or 0

    # Align thread_id to survivor's primary thread when possible
    survivor_thread = db.execute(
        select(RawEmail.thread_id)
        .where(RawEmail.object_id == survivor_id, RawEmail.thread_id.is_not(None))
        .order_by(RawEmail.received_at.asc().nulls_last())
        .limit(1)
    ).scalar_one_or_none()
    if survivor_thread:
        db.execute(
            update(RawEmail)
            .where(RawEmail.object_id == survivor_id, RawEmail.thread_id.is_not(None))
            .values(thread_id=survivor_thread)
        )
        # Point gmail refs that pointed at loser's threads onto survivor thread
        loser_thread_ids = list(
            db.execute(
                select(RawEmail.thread_id)
                .where(RawEmail.object_id == survivor_id)
                .distinct()
            )
            .scalars()
            .all()
        )
        # already all survivor_thread after update above; keep refs consistent
        for ref in db.execute(
            select(EmailThreadGmailRef).where(
                EmailThreadGmailRef.thread_id.in_(
                    [t for t in loser_thread_ids if t and t != survivor_thread]
                )
            )
        ).scalars():
            # If (mailbox, gmail_thread_id) already maps to survivor, drop duplicate ref
            clash = db.execute(
                select(EmailThreadGmailRef).where(
                    EmailThreadGmailRef.mailbox == ref.mailbox,
                    EmailThreadGmailRef.gmail_thread_id == ref.gmail_thread_id,
                    EmailThreadGmailRef.thread_id == survivor_thread,
                )
            ).scalar_one_or_none()
            if clash:
                db.delete(ref)
            else:
                ref.thread_id = survivor_thread

    res = db.execute(
        update(Activity)
        .where(Activity.object_id == loser_id)
        .values(object_id=survivor_id)
    )
    counts["activity"] = res.rowcount or 0

    res = db.execute(
        update(Document)
        .where(Document.object_id == loser_id)
        .values(object_id=survivor_id)
    )
    counts["document"] = res.rowcount or 0

    res = db.execute(
        update(AiExtraction)
        .where(AiExtraction.object_id == loser_id)
        .values(object_id=survivor_id)
    )
    counts["ai_extraction"] = res.rowcount or 0

    res = db.execute(
        update(Notification)
        .where(Notification.object_id == loser_id)
        .values(object_id=survivor_id)
    )
    counts["notification"] = res.rowcount or 0

    # Tags: move unique keys only (session autoflush is off — track locally).
    loser_tags = list(
        db.execute(
            select(BusinessObjectTag).where(BusinessObjectTag.object_id == loser_id)
        ).scalars()
    )
    survivor_tag_ids = {
        t.tag_id
        for t in db.execute(
            select(BusinessObjectTag).where(BusinessObjectTag.object_id == survivor_id)
        ).scalars()
    }
    # Include pending session moves already assigned to survivor.
    for t in db.new | db.dirty:
        if isinstance(t, BusinessObjectTag) and t.object_id == survivor_id:
            survivor_tag_ids.add(t.tag_id)
    moved = 0
    for t in loser_tags:
        if t.tag_id in survivor_tag_ids:
            db.delete(t)
        else:
            t.object_id = survivor_id
            survivor_tag_ids.add(t.tag_id)
            moved += 1
    counts["tags"] = moved
    db.flush()

    # People: skip PK collisions
    for p in list(
        db.execute(select(ObjectPerson).where(ObjectPerson.object_id == loser_id)).scalars()
    ):
        exists = db.execute(
            select(ObjectPerson).where(
                ObjectPerson.object_id == survivor_id,
                ObjectPerson.contact_id == p.contact_id,
            )
        ).scalar_one_or_none()
        if exists:
            db.delete(p)
        else:
            p.object_id = survivor_id

    # Relationships: re-point ends that reference loser
    for rel in list(
        db.execute(
            select(ObjectRelationship).where(
                (ObjectRelationship.from_object_id == loser_id)
                | (ObjectRelationship.to_object_id == loser_id)
            )
        ).scalars()
    ):
        new_from = survivor_id if rel.from_object_id == loser_id else rel.from_object_id
        new_to = survivor_id if rel.to_object_id == loser_id else rel.to_object_id
        if new_from == new_to:
            db.delete(rel)
            continue
        clash = db.execute(
            select(ObjectRelationship).where(
                ObjectRelationship.from_object_id == new_from,
                ObjectRelationship.to_object_id == new_to,
                ObjectRelationship.relation == rel.relation,
            )
        ).scalar_one_or_none()
        if clash:
            db.delete(rel)
        else:
            rel.from_object_id = new_from
            rel.to_object_id = new_to

    return counts


def merge_cluster(
    db: Session,
    cluster: MergeCluster,
    *,
    dry_run: bool = True,
    reason: str = "merged_gmail_thread_duplicate",
) -> dict[str, Any]:
    objs = [
        db.get(BusinessObject, oid)
        for oid in cluster.object_ids
        if db.get(BusinessObject, oid) is not None
    ]
    objs = [o for o in objs if o is not None and o.status != UniversalStatus.cancelled]
    if len(objs) < 2:
        return {"status": "skipped", "reason": "fewer_than_2_active", "cluster": cluster.as_dict()}

    email_counts = {
        o.id: int(
            db.execute(
                select(func.count()).select_from(RawEmail).where(RawEmail.object_id == o.id)
            ).scalar()
            or 0
        )
        for o in objs
    }
    survivor = choose_survivor(objs, email_counts=email_counts)
    losers = [o for o in objs if o.id != survivor.id]
    cluster.survivor_id = survivor.id
    cluster.loser_ids = [o.id for o in losers]

    result: dict[str, Any] = {
        "status": "dry_run" if dry_run else "merged",
        "signal": cluster.signal,
        "mailbox": cluster.mailbox,
        "gmail_thread_id": cluster.gmail_thread_id,
        "survivor": survivor.code,
        "losers": [o.code for o in losers],
        "detail": cluster.detail,
        "moved": {},
    }
    if dry_run:
        return result

    moved_total: dict[str, int] = {}
    for loser in losers:
        counts = _repoint_children(db, loser_id=loser.id, survivor_id=survivor.id)
        for k, v in counts.items():
            moved_total[k] = moved_total.get(k, 0) + v
        old_status = loser.status
        loser.status = UniversalStatus.cancelled
        write_audit(
            db,
            entity="business_object",
            entity_id=loser.id,
            field="status",
            old=old_status.value if hasattr(old_status, "value") else old_status,
            new=UniversalStatus.cancelled.value,
            changed_by=None,
            reason=f"{reason}:merged_into:{survivor.code}",
        )
        write_audit(
            db,
            entity="business_object",
            entity_id=survivor.id,
            field="merged_from",
            old=None,
            new=loser.code,
            changed_by=None,
            reason=reason,
        )
        db.add(
            Activity(
                object_id=survivor.id,
                activity_type=ActivityType.ai_action,
                source_type_val=SourceType.system,
                description=f"Merged duplicate {loser.code} into {survivor.code}",
                changes={
                    "action": "merge_duplicate",
                    "signal": cluster.signal,
                    "loser": loser.code,
                    "survivor": survivor.code,
                    "mailbox": cluster.mailbox,
                    "gmail_thread_id": cluster.gmail_thread_id,
                    **(cluster.detail or {}),
                },
            )
        )

    result["moved"] = moved_total
    db.flush()
    return result


def _recipient_set(raw: RawEmail) -> set[str]:
    out: set[str] = set()
    for addr in list(raw.to_emails or []) + list(raw.cc_emails or []):
        if addr and isinstance(addr, str):
            out.add(addr.strip().lower())
    return out


def _recipients_compatible(a: RawEmail, b: RawEmail) -> bool:
    """Avoid merging mass templates to different parties; allow resends/CC copies."""
    ta, tb = _recipient_set(a), _recipient_set(b)
    if not ta and not tb:
        return True
    if not ta or not tb:
        return True
    return bool(ta & tb)


def find_near_duplicate_clusters(
    db: Session, *, limit: int | None = None
) -> list[MergeCluster]:
    """Clusters matching the soft create-gate (from+subj+body+window+recipient overlap)."""
    from collections import defaultdict
    from datetime import timedelta

    from app.core.config import get_settings
    from app.services.conversation_dedupe import (
        body_fingerprint,
        is_distinctive_subject,
        normalize_subject,
    )

    settings = get_settings()
    window = timedelta(minutes=settings.near_duplicate_window_minutes)

    rows = list(
        db.execute(
            select(RawEmail)
            .join(BusinessObject, BusinessObject.id == RawEmail.object_id)
            .where(
                RawEmail.object_id.is_not(None),
                BusinessObject.status.notin_(
                    [UniversalStatus.cancelled, UniversalStatus.completed]
                ),
                RawEmail.from_email.is_not(None),
                RawEmail.subject.is_not(None),
            )
            .order_by(RawEmail.received_at.asc().nulls_last())
        )
        .scalars()
        .all()
    )

    by_key: dict[tuple[str, str], list[RawEmail]] = defaultdict(list)
    for raw in rows:
        if not is_distinctive_subject(raw.subject):
            continue
        key = ((raw.from_email or "").strip().lower(), normalize_subject(raw.subject))
        if not key[0] or not key[1]:
            continue
        by_key[key].append(raw)

    clusters: list[MergeCluster] = []
    for (frm, subj), items in by_key.items():
        if len(items) < 2:
            continue
        # Precompute fingerprints; drop rows without a usable body print.
        fps: dict[uuid.UUID, str] = {}
        usable: list[RawEmail] = []
        for raw in items:
            fp = body_fingerprint(raw.body_text)
            if fp:
                fps[raw.id] = fp
                usable.append(raw)
        if len(usable) < 2:
            continue

        # Connected components: edge if same fingerprint, within window of some
        # component member, and overlapping To/CC (or missing recipients).
        parent = {r.id: r.id for r in usable}

        def find(x: uuid.UUID) -> uuid.UUID:
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        def union(a: uuid.UUID, b: uuid.UUID) -> None:
            ra, rb = find(a), find(b)
            if ra != rb:
                parent[rb] = ra

        by_id = {r.id: r for r in usable}
        for i, a in enumerate(usable):
            for b in usable[i + 1 :]:
                if fps[a.id] != fps[b.id]:
                    continue
                if a.received_at and b.received_at:
                    if abs((b.received_at - a.received_at).total_seconds()) > window.total_seconds():
                        continue
                if not _recipients_compatible(a, b):
                    continue
                union(a.id, b.id)

        components: dict[uuid.UUID, list[RawEmail]] = {}
        for r in usable:
            components.setdefault(find(r.id), []).append(r)

        for group in components.values():
            obj_ids = list({g.object_id for g in group if g.object_id})
            if len(obj_ids) < 2:
                continue
            codes = []
            for oid in obj_ids:
                obj = db.get(BusinessObject, oid)
                if obj:
                    codes.append(obj.code)
            clusters.append(
                MergeCluster(
                    mailbox="near_duplicate",
                    gmail_thread_id="",
                    object_ids=obj_ids,
                    codes=sorted(codes),
                    signal="near_duplicate",
                    detail={
                        "from_email": frm,
                        "subject": subj[:120],
                        "body_fingerprint": fps[group[0].id][:16],
                        "raw_count": len(group),
                    },
                )
            )
            if limit and len(clusters) >= limit:
                return clusters
    return clusters


def merge_all_near_duplicate_objects(
    db: Session,
    *,
    dry_run: bool = True,
    limit: int | None = None,
    only_codes: set[str] | None = None,
) -> dict[str, Any]:
    clusters = find_near_duplicate_clusters(db, limit=limit)
    if only_codes:
        clusters = [c for c in clusters if only_codes.intersection(set(c.codes))]
    unique: list[MergeCluster] = []
    seen: set[frozenset[uuid.UUID]] = set()
    for c in clusters:
        key = frozenset(c.object_ids)
        if key in seen:
            continue
        seen.add(key)
        unique.append(c)

    results = []
    merged = 0
    skipped = 0
    for c in unique:
        r = merge_cluster(
            db,
            c,
            dry_run=dry_run,
            reason="merged_near_duplicate",
        )
        results.append(r)
        if r.get("status") == "merged":
            merged += 1
        elif r.get("status") == "skipped":
            skipped += 1
    return {
        "clusters": len(unique),
        "merged": merged,
        "skipped": skipped,
        "dry_run": dry_run,
        "signal": "near_duplicate",
        "results": results,
    }


def merge_all_gmail_thread_duplicates(
    db: Session,
    *,
    dry_run: bool = True,
    limit: int | None = None,
    only_codes: set[str] | None = None,
) -> dict[str, Any]:
    clusters = find_gmail_thread_duplicate_clusters(db, limit=limit)
    if only_codes:
        clusters = [
            c for c in clusters if only_codes.intersection(set(c.codes))
        ]
    # Same conversation often appears once per mailbox (different gmail_thread_id).
    # Dedupe by object-id set so we merge each BO group once.
    unique: list[MergeCluster] = []
    seen: set[frozenset[uuid.UUID]] = set()
    for c in clusters:
        key = frozenset(c.object_ids)
        if key in seen:
            continue
        seen.add(key)
        unique.append(c)
    clusters = unique

    results = []
    merged = 0
    skipped = 0
    for c in clusters:
        r = merge_cluster(db, c, dry_run=dry_run)
        results.append(r)
        if r.get("status") == "merged":
            merged += 1
        elif r.get("status") == "skipped":
            skipped += 1
    return {
        "clusters": len(clusters),
        "merged": merged,
        "skipped": skipped,
        "dry_run": dry_run,
        "results": results,
    }
