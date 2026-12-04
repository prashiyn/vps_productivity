"""Deterministic entity resolution: domain → exact email → fuzzy suggestion (docs/06 §3)."""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from difflib import SequenceMatcher

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.models.identity import Contact, Organization

_EMAIL_RE = re.compile(r"^[^@\s]+@([^@\s]+)$")


@dataclass
class FuzzyCandidate:
    kind: str  # organization | contact
    id: uuid.UUID
    label: str
    score: float


@dataclass
class EntityResolutionResult:
    organization_id: uuid.UUID | None = None
    contact_id: uuid.UUID | None = None
    match_method: str | None = None  # domain | exact_email | None
    confidence: float = 0.0
    suggestions: list[FuzzyCandidate] = field(default_factory=list)


def extract_domain(email: str | None) -> str | None:
    if not email:
        return None
    email = email.strip().lower()
    # allow "Name <addr@dom>"
    if "<" in email and ">" in email:
        m = re.search(r"<([^>]+)>", email)
        if m:
            email = m.group(1).strip().lower()
    m = _EMAIL_RE.match(email)
    return m.group(1).lower() if m else None


def normalize_email(email: str | None) -> str | None:
    if not email:
        return None
    email = email.strip().lower()
    if "<" in email and ">" in email:
        m = re.search(r"<([^>]+)>", email)
        if m:
            email = m.group(1).strip().lower()
    return email if "@" in email else None


def _pg_trgm_available(db: Session) -> bool:
    try:
        row = db.execute(text("SELECT 1 FROM pg_extension WHERE extname = 'pg_trgm'")).scalar()
        return row is not None
    except Exception:
        return False


def _simple_similarity(a: str, b: str) -> float:
    return SequenceMatcher(None, a.lower().strip(), b.lower().strip()).ratio()


def resolve_entities(
    db: Session,
    from_email: str | None,
    *,
    organization_name_hint: str | None = None,
    contact_name_hint: str | None = None,
    fuzzy_threshold: float = 0.4,
    fuzzy_limit: int = 5,
) -> EntityResolutionResult:
    """Resolve sender to organization + contact. Fuzzy hits are suggestions only."""
    result = EntityResolutionResult()
    domain = extract_domain(from_email)
    email = normalize_email(from_email)

    # 1) Domain match
    if domain:
        orgs = db.execute(select(Organization)).scalars().all()
        for org in orgs:
            domains = [d.lower() for d in (org.email_domains or []) if isinstance(d, str)]
            if domain in domains:
                result.organization_id = org.id
                result.match_method = "domain"
                result.confidence = 0.95
                break

    # 2) Exact email on contact
    if email:
        contacts = db.execute(select(Contact)).scalars().all()
        for contact in contacts:
            addrs = [a.lower() for a in (contact.email_addresses or []) if isinstance(a, str)]
            if email in addrs:
                result.contact_id = contact.id
                if result.organization_id is None and contact.organization_id:
                    result.organization_id = contact.organization_id
                if result.match_method is None:
                    result.match_method = "exact_email"
                    result.confidence = 0.98
                elif result.match_method == "domain":
                    result.confidence = max(result.confidence, 0.97)
                break

    # 3) Fuzzy suggestions (never auto-applied)
    if result.organization_id is None or result.contact_id is None:
        result.suggestions = _fuzzy_suggestions(
            db,
            organization_name_hint=organization_name_hint,
            contact_name_hint=contact_name_hint,
            threshold=fuzzy_threshold,
            limit=fuzzy_limit,
        )

    return result


def _fuzzy_suggestions(
    db: Session,
    *,
    organization_name_hint: str | None,
    contact_name_hint: str | None,
    threshold: float,
    limit: int,
) -> list[FuzzyCandidate]:
    candidates: list[FuzzyCandidate] = []
    use_trgm = _pg_trgm_available(db)

    if organization_name_hint:
        hint = organization_name_hint.strip()
        if use_trgm:
            try:
                rows = db.execute(
                    text(
                        """
                        SELECT id, legal_name,
                               GREATEST(
                                 similarity(legal_name, :hint),
                                 COALESCE((
                                   SELECT MAX(similarity(alias, :hint))
                                   FROM jsonb_array_elements_text(COALESCE(aliases, '[]'::jsonb)) AS alias
                                 ), 0)
                               ) AS score
                        FROM organization
                        WHERE similarity(legal_name, :hint) > :thr
                           OR EXISTS (
                             SELECT 1 FROM jsonb_array_elements_text(COALESCE(aliases, '[]'::jsonb)) AS alias
                             WHERE similarity(alias, :hint) > :thr
                           )
                        ORDER BY score DESC
                        LIMIT :lim
                        """
                    ),
                    {"hint": hint, "thr": threshold, "lim": limit},
                ).all()
                for row in rows:
                    candidates.append(
                        FuzzyCandidate(
                            kind="organization",
                            id=row.id,
                            label=row.legal_name,
                            score=float(row.score or 0),
                        )
                    )
            except Exception:
                use_trgm = False

        if not use_trgm or not candidates:
            orgs = db.execute(select(Organization)).scalars().all()
            scored: list[FuzzyCandidate] = []
            for org in orgs:
                names = [org.legal_name] + [a for a in (org.aliases or []) if isinstance(a, str)]
                best = max((_simple_similarity(hint, n) for n in names), default=0.0)
                if best >= threshold:
                    scored.append(
                        FuzzyCandidate(kind="organization", id=org.id, label=org.legal_name, score=best)
                    )
            scored.sort(key=lambda c: c.score, reverse=True)
            # merge unique
            seen = {c.id for c in candidates}
            for c in scored:
                if c.id not in seen:
                    candidates.append(c)
                    seen.add(c.id)

    if contact_name_hint:
        hint = contact_name_hint.strip()
        contacts = db.execute(select(Contact)).scalars().all()
        scored_c: list[FuzzyCandidate] = []
        for contact in contacts:
            score = _simple_similarity(hint, contact.full_name)
            if use_trgm:
                try:
                    score = float(
                        db.execute(
                            text("SELECT similarity(:a, :b)"),
                            {"a": contact.full_name, "b": hint},
                        ).scalar()
                        or score
                    )
                except Exception:
                    pass
            if score >= threshold:
                scored_c.append(
                    FuzzyCandidate(
                        kind="contact", id=contact.id, label=contact.full_name, score=score
                    )
                )
        scored_c.sort(key=lambda c: c.score, reverse=True)
        seen = {c.id for c in candidates}
        for c in scored_c[:limit]:
            if c.id not in seen:
                candidates.append(c)

    candidates.sort(key=lambda c: c.score, reverse=True)
    return candidates[:limit]
