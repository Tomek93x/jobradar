"""Interview preparation for a CV-offer pair: generated in the worker, cached, rate limited.

Same rules as the AI assessment: the quota is reserved before the job is enqueued (one row
in llm_usage), released when the call fails or a current result already exists, and the same
inputs never cost a second call (input hash + deterministic job id).
"""

import hashlib
import json
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from jobradar.config import Settings
from jobradar.embeddings.indexing import cv_embedding_text, offer_embedding_text
from jobradar.llm.interview import PREP_PROMPT_VERSION, QuestionGenerator
from jobradar.models import CV, InterviewPrepResult, JobOffer, LlmUsage
from jobradar.observability.metrics import record_llm_usage
from jobradar.services.assessment import release_reservation
from jobradar.skills.extraction import CvSkills


def offer_gaps(cv: CV, offer: JobOffer) -> list[str]:
    """The offer's technologies the CV does not mention (dictionary-based)."""
    have = CvSkills(cv.content)
    return sorted((s for s in offer.skills or [] if not have.has(s)), key=str.lower)


def prep_input_hash(model: str, cv: CV, offer: JobOffer) -> str:
    """Cache key: prompt version, model, both texts and the gaps (offer.company loaded)."""
    payload = json.dumps(
        [PREP_PROMPT_VERSION, model, cv_embedding_text(cv), offer_embedding_text(offer),
         offer_gaps(cv, offer)],
        ensure_ascii=False,
    )  # fmt: skip
    return hashlib.sha256(payload.encode()).hexdigest()


def prep_job_id(cv_id: int, offer_id: int, input_hash: str) -> str:
    return f"interview:{cv_id}:{offer_id}:{input_hash[:16]}"


async def current_prep(
    session: AsyncSession, model: str, cv: CV, offer: JobOffer
) -> InterviewPrepResult | None:
    """Stored questions if they were generated from exactly the current inputs."""
    stored = await session.scalar(
        select(InterviewPrepResult).where(
            InterviewPrepResult.cv_id == cv.id, InterviewPrepResult.offer_id == offer.id
        )
    )
    if stored is None or stored.input_hash != prep_input_hash(model, cv, offer):
        return None
    return stored


async def prepare_interview(
    session: AsyncSession,
    generator: QuestionGenerator,
    settings: Settings,
    *,
    cv_id: int,
    offer_id: int,
    reservation_id: int,
    now: datetime,
) -> InterviewPrepResult | None:
    """Worker job body; charged to an already reserved usage row (released on failure)."""
    cv = await session.get(CV, cv_id)
    offer = await session.get(JobOffer, offer_id, options=[selectinload(JobOffer.company)])
    reservation = await session.get(LlmUsage, reservation_id)
    if cv is None or offer is None or reservation is None:
        await release_reservation(session, reservation_id)
        return None
    existing = await current_prep(session, generator.model, cv, offer)
    if existing is not None:
        await release_reservation(session, reservation_id)
        return existing

    gaps = offer_gaps(cv, offer)
    try:
        result = await generator.generate(cv_embedding_text(cv), offer_embedding_text(offer), gaps)
    except Exception:
        await release_reservation(session, reservation_id)
        raise
    record_llm_usage(
        "interview",
        result.model_version,
        result.input_tokens,
        result.output_tokens,
        settings.llm_price_input_usd_per_mtok,
        settings.llm_price_output_usd_per_mtok,
    )
    reservation.model = result.model_version
    reservation.input_tokens, reservation.output_tokens = result.input_tokens, result.output_tokens

    stored = await session.scalar(
        select(InterviewPrepResult).where(
            InterviewPrepResult.cv_id == cv_id, InterviewPrepResult.offer_id == offer_id
        )
    )
    if stored is None:
        stored = InterviewPrepResult(cv_id=cv_id, offer_id=offer_id)
        session.add(stored)
    stored.model = result.model_version
    stored.input_hash = prep_input_hash(generator.model, cv, offer)
    stored.questions = [q.model_dump() for q in result.prep.questions]
    stored.gaps = gaps
    stored.created_at = now
    await session.commit()
    return stored
