"""LLM assessment of CV-offer pairs: cache, quota per user (or per IP for demo), concurrency."""

import asyncio
import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from jobradar.config import Settings
from jobradar.embeddings.indexing import cv_embedding_text, offer_embedding_text
from jobradar.llm import AssessmentResult, LLMError, MatchScorer
from jobradar.llm.prompt import PROMPT_VERSION
from jobradar.models import CV, JobOffer, LlmUsage, MatchResult, User
from jobradar.repositories.matching import similarity_for_offer, top_offers_for_cv

QUOTA_WINDOW = timedelta(hours=24)


# --- quota ---


@dataclass(frozen=True)
class QuotaSubject:
    """Who LLM calls are charged to."""

    key: str  # "user:<id>", "ip:<address>" or "cv-upload:ip:<address>"
    user_id: int | None
    limit: int


def quota_subject_for(user: User, client_ip: str, settings: Settings) -> QuotaSubject:
    """Regular users have their own quota. The demo account is shared by every visitor and
    guest accounts are free to create, so their calls are charged to the client IP: one visitor
    cannot exhaust the demo for others, nor get a new quota by uploading another CV."""
    if user.is_demo or user.is_guest:
        return QuotaSubject(f"ip:{client_ip}", user.id, settings.llm_daily_limit_per_ip)
    return QuotaSubject(f"user:{user.id}", user.id, settings.llm_daily_limit_per_user)


@dataclass(frozen=True)
class Quota:
    limit: int
    used: int

    @property
    def remaining(self) -> int:
        return max(self.limit - self.used, 0)


class QuotaExceededError(Exception):
    def __init__(self, quota: Quota, needed: int) -> None:
        super().__init__(f"LLM quota exceeded: need {needed}, {quota.remaining} left")
        self.quota = quota
        self.needed = needed


async def get_quota(session: AsyncSession, subject: QuotaSubject) -> Quota:
    used = await session.scalar(
        select(func.count(LlmUsage.id)).where(
            LlmUsage.quota_key == subject.key,
            LlmUsage.created_at > func.now() - QUOTA_WINDOW,
        )
    )
    return Quota(limit=subject.limit, used=used or 0)


async def reserve_quota(
    session: AsyncSession, subject: QuotaSubject, model: str, count: int
) -> list[LlmUsage]:
    """Atomically check the quota and insert `count` usage rows; commits.

    A transaction-scoped advisory lock on the quota key serialises concurrent reservations
    for the same subject (works for IP keys too, which have no row to lock).
    Raises QuotaExceededError (nothing reserved) if the remaining quota is too small.
    """
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtext(:key))"), {"key": subject.key}
    )
    quota = await get_quota(session, subject)
    if quota.remaining < count:
        await session.rollback()
        raise QuotaExceededError(quota, needed=count)
    reservations = [
        LlmUsage(user_id=subject.user_id, quota_key=subject.key, model=model) for _ in range(count)
    ]
    session.add_all(reservations)
    await session.commit()  # also releases the advisory lock
    return reservations


# --- cache ---


def assessment_input_hash(model: str, cv_text: str, offer_text: str) -> str:
    """Cache key: same prompt version, model and texts => same assessment, no new LLM call."""
    payload = json.dumps([PROMPT_VERSION, model, cv_text, offer_text], ensure_ascii=False)
    return hashlib.sha256(payload.encode()).hexdigest()


def input_hash_for(model: str, cv: CV, offer: JobOffer) -> str:
    """Cache key of a CV-offer pair for the given model (offer.company must be loaded)."""
    return assessment_input_hash(model, cv_embedding_text(cv), offer_embedding_text(offer))


def is_current(match: MatchResult | None, input_hash: str) -> bool:
    """True if `match` holds an assessment computed from exactly these inputs."""
    return match is not None and match.llm_score is not None and match.llm_input_hash == input_hash


async def current_assessments(
    session: AsyncSession, model: str, cv: CV, offers: Sequence[JobOffer]
) -> dict[int, MatchResult]:
    """Up-to-date stored assessments for the CV and offers, by offer id (one query)."""
    if not offers:
        return {}
    rows = (
        await session.execute(
            select(MatchResult).where(
                MatchResult.cv_id == cv.id,
                MatchResult.offer_id.in_([o.id for o in offers]),
                MatchResult.llm_score.is_not(None),
            )
        )
    ).scalars()
    by_offer = {m.offer_id: m for m in rows}
    return {
        o.id: by_offer[o.id]
        for o in offers
        if o.id in by_offer and is_current(by_offer[o.id], input_hash_for(model, cv, o))
    }


def store_assessment(
    session: AsyncSession,
    existing: MatchResult | None,
    *,
    cv_id: int,
    offer_id: int,
    similarity: float,
    outcome: AssessmentResult,
    input_hash: str,
    reservation: LlmUsage,
) -> MatchResult:
    """Write an LLM outcome into match_results (insert or update) and its usage row."""
    reservation.model = outcome.model_version
    reservation.input_tokens = outcome.input_tokens
    reservation.output_tokens = outcome.output_tokens
    match = existing or MatchResult(cv_id=cv_id, offer_id=offer_id)
    if existing is None:
        session.add(match)
    assessment = outcome.assessment
    match.similarity = similarity
    match.llm_score = assessment.score
    match.llm_strengths = assessment.strengths
    match.llm_gaps = assessment.gaps
    match.llm_rationale = assessment.rationale
    match.llm_model = outcome.model_version
    match.llm_input_hash = input_hash
    match.scored_at = datetime.now(UTC)
    return match


# --- batch assessment of top matches (synchronous API) ---


@dataclass
class AssessedMatch:
    offer: JobOffer
    similarity: float
    match: MatchResult | None  # None if the LLM call for this offer failed
    cached: bool


async def assess_top_matches(
    session: AsyncSession,
    scorer: MatchScorer,
    cv: CV,
    *,
    limit: int,
    subject: QuotaSubject,
    max_concurrency: int,
    private: bool,
) -> tuple[list[AssessedMatch], Quota]:
    """Assess the CV's top `limit` vector matches with the LLM; best LLM score first.

    Pairs already assessed with identical inputs come from match_results without an LLM call.
    New calls are charged to `subject`; if its quota cannot cover all of them, nothing is called
    and QuotaExceededError is raised. If every call fails, the first LLMError is raised; partial
    failures return those offers without an assessment and are not charged.
    """
    cv_id = cv.id
    cv_text = cv_embedding_text(cv)
    candidates = await top_offers_for_cv(session, cv_id, limit, private=private)
    existing = {
        m.offer_id: m
        for m in (
            await session.execute(
                select(MatchResult).where(
                    MatchResult.cv_id == cv_id,
                    MatchResult.offer_id.in_([offer.id for offer, _ in candidates]),
                )
            )
        ).scalars()
    }

    results: dict[int, AssessedMatch] = {}
    todo: list[tuple[JobOffer, float, str, str]] = []  # offer, similarity, offer text, hash
    for offer, similarity in candidates:
        offer_text = offer_embedding_text(offer)
        input_hash = assessment_input_hash(scorer.model, cv_text, offer_text)
        match = existing.get(offer.id)
        if match is not None and is_current(match, input_hash):
            match.similarity = similarity
            results[offer.id] = AssessedMatch(offer, similarity, match, cached=True)
        else:
            todo.append((offer, similarity, offer_text, input_hash))

    if todo:
        reservations = await reserve_quota(session, subject, scorer.model, len(todo))
        semaphore = asyncio.Semaphore(max_concurrency)

        async def call(offer_text: str) -> AssessmentResult:
            async with semaphore:
                return await scorer.assess(cv_text, offer_text)

        outcomes = await asyncio.gather(
            *(call(offer_text) for _, _, offer_text, _ in todo), return_exceptions=True
        )

        errors: list[BaseException] = []
        for (offer, similarity, _, input_hash), reservation, outcome in zip(
            todo, reservations, outcomes, strict=True
        ):
            if isinstance(outcome, BaseException):
                errors.append(outcome)
                await session.delete(reservation)  # failed calls do not consume quota
                results[offer.id] = AssessedMatch(offer, similarity, None, cached=False)
                continue
            match = store_assessment(
                session,
                existing.get(offer.id),
                cv_id=cv_id,
                offer_id=offer.id,
                similarity=similarity,
                outcome=outcome,
                input_hash=input_hash,
                reservation=reservation,
            )
            results[offer.id] = AssessedMatch(offer, similarity, match, cached=False)
        await session.commit()

        if len(errors) == len(todo):
            first = errors[0]
            if isinstance(first, LLMError):
                raise first
            raise LLMError(f"LLM assessment failed: {first!r}") from first
    else:
        await session.commit()  # persist refreshed similarities of cached matches

    quota = await get_quota(session, subject)
    ordered = sorted(
        results.values(),
        key=lambda m: (m.match is None, -(m.match.llm_score or 0) if m.match else 0, -m.similarity),
    )
    return ordered, quota


# --- single pair (background job) ---


def assessment_job_id(cv_id: int, offer_id: int, input_hash: str) -> str:
    """Same inputs => same job id, so arq drops duplicate clicks instead of paying twice."""
    return f"assess:{cv_id}:{offer_id}:{input_hash[:16]}"


async def release_reservation(session: AsyncSession, reservation_id: int) -> None:
    reservation = await session.get(LlmUsage, reservation_id)
    if reservation is not None:
        await session.delete(reservation)
    await session.commit()


async def assess_pair(
    session: AsyncSession,
    scorer: MatchScorer,
    *,
    cv_id: int,
    offer_id: int,
    reservation_id: int,
) -> MatchResult | None:
    """Assess one CV-offer pair, charged to an already reserved usage row.

    Returns the stored MatchResult, or None if the CV or offer no longer exists. A still-current
    assessment is reused and the reservation released; on LLM failure the reservation is
    released and the error re-raised.
    """
    cv = await session.get(CV, cv_id)
    offer = await session.get(JobOffer, offer_id, options=[selectinload(JobOffer.company)])
    reservation = await session.get(LlmUsage, reservation_id)
    if cv is None or offer is None or reservation is None:
        await release_reservation(session, reservation_id)
        return None

    input_hash = input_hash_for(scorer.model, cv, offer)
    existing = (
        await session.execute(
            select(MatchResult).where(MatchResult.cv_id == cv_id, MatchResult.offer_id == offer_id)
        )
    ).scalar_one_or_none()
    if is_current(existing, input_hash):
        await release_reservation(session, reservation_id)
        return existing

    similarity = await similarity_for_offer(session, cv_id, offer_id)
    try:
        outcome = await scorer.assess(cv_embedding_text(cv), offer_embedding_text(offer))
    except Exception:
        await release_reservation(session, reservation_id)
        raise

    match = store_assessment(
        session,
        existing,
        cv_id=cv_id,
        offer_id=offer_id,
        similarity=similarity if similarity is not None else 0.0,
        outcome=outcome,
        input_hash=input_hash,
        reservation=reservation,
    )
    await session.commit()
    return match
