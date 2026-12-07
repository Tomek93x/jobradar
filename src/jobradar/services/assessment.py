"""LLM assessment of a CV's top vector matches: cache, per-user quota, bounded concurrency."""

import asyncio
import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from jobradar.embeddings.indexing import cv_embedding_text, offer_embedding_text
from jobradar.llm import AssessmentResult, LLMError, MatchScorer
from jobradar.llm.prompt import PROMPT_VERSION
from jobradar.models import CV, JobOffer, LlmUsage, MatchResult, User
from jobradar.repositories.matching import top_offers_for_cv

QUOTA_WINDOW = timedelta(hours=24)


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


@dataclass
class AssessedMatch:
    offer: JobOffer
    similarity: float
    match: MatchResult | None  # None if the LLM call for this offer failed
    cached: bool


def assessment_input_hash(model: str, cv_text: str, offer_text: str) -> str:
    """Cache key: same prompt version, model and texts => same assessment, no new LLM call."""
    payload = json.dumps([PROMPT_VERSION, model, cv_text, offer_text], ensure_ascii=False)
    return hashlib.sha256(payload.encode()).hexdigest()


async def get_quota(session: AsyncSession, user_id: int, limit: int) -> Quota:
    used = await session.scalar(
        select(func.count(LlmUsage.id)).where(
            LlmUsage.user_id == user_id,
            LlmUsage.created_at > func.now() - QUOTA_WINDOW,
        )
    )
    return Quota(limit=limit, used=used or 0)


async def assess_top_matches(
    session: AsyncSession,
    scorer: MatchScorer,
    cv: CV,
    *,
    limit: int,
    daily_limit: int,
    max_concurrency: int,
) -> tuple[list[AssessedMatch], Quota]:
    """Assess the CV's top `limit` vector matches with the LLM; best LLM score first.

    Pairs already assessed with identical inputs come from match_results without an LLM call.
    New calls count against the user's rolling 24 h quota; if the quota cannot cover all of
    them, nothing is called and QuotaExceededError is raised. If every call fails, the first
    LLMError is raised; partial failures return those offers without an assessment.
    """
    user_id, cv_id = cv.user_id, cv.id
    cv_text = cv_embedding_text(cv)
    candidates = await top_offers_for_cv(session, cv_id, limit)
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
        if match is not None and match.llm_input_hash == input_hash and match.llm_score is not None:
            match.similarity = similarity
            results[offer.id] = AssessedMatch(offer, similarity, match, cached=True)
        else:
            todo.append((offer, similarity, offer_text, input_hash))

    if todo:
        # Reserve quota under a per-user row lock, so parallel requests cannot overspend it.
        await session.execute(select(User.id).where(User.id == user_id).with_for_update())
        quota = await get_quota(session, user_id, daily_limit)
        if quota.remaining < len(todo):
            await session.rollback()
            raise QuotaExceededError(quota, needed=len(todo))
        reservations = [LlmUsage(user_id=user_id, model=scorer.model) for _ in todo]
        session.add_all(reservations)
        await session.commit()  # releases the lock before the slow LLM calls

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
            reservation.model = outcome.model_version
            reservation.input_tokens = outcome.input_tokens
            reservation.output_tokens = outcome.output_tokens
            match = existing.get(offer.id) or MatchResult(cv_id=cv_id, offer_id=offer.id)
            if match.id is None:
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
            results[offer.id] = AssessedMatch(offer, similarity, match, cached=False)
        await session.commit()

        if len(errors) == len(todo):
            first = errors[0]
            if isinstance(first, LLMError):
                raise first
            raise LLMError(f"LLM assessment failed: {first!r}") from first
    else:
        await session.commit()  # persist refreshed similarities of cached matches

    quota = await get_quota(session, user_id, daily_limit)
    ordered = sorted(
        results.values(),
        key=lambda m: (m.match is None, -(m.match.llm_score or 0) if m.match else 0, -m.similarity),
    )
    return ordered, quota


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
