"""Vector search: offers closest to a CV by cosine similarity (pgvector)."""

import enum

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from jobradar.models import CV, PUBLIC_SOURCES, JobOffer
from jobradar.visibility import visible_offers


class CvEmbeddingState(enum.Enum):
    MISSING_CV = "missing_cv"
    PENDING = "pending"
    READY = "ready"


async def cv_embedding_state(session: AsyncSession, cv_id: int) -> CvEmbeddingState:
    """Check the CV without transferring its 1024-float vector."""
    query = select(CV.embedding.is_not(None)).where(CV.id == cv_id)
    has_embedding = (await session.execute(query)).scalar_one_or_none()
    if has_embedding is None:
        return CvEmbeddingState.MISSING_CV
    return CvEmbeddingState.READY if has_embedding else CvEmbeddingState.PENDING


async def top_offers_for_cv(
    session: AsyncSession, cv_id: int, limit: int, *, private: bool, real_only: bool = False
) -> list[tuple[JobOffer, float]]:
    """Top `limit` offers by cosine similarity to the CV, in ONE query.

    `real_only` skips the demo offers (seed / manual) and keeps the ones fetched from job
    sources: the demo offers are written for typical profiles and would otherwise fill the top.
    `private`: include offers scraped from portals (the owner only, see jobradar.visibility).

    The CV vector comes from a scalar subquery (it never travels to Python), and the company
    is joined eagerly, so the number of queries does not grow with `limit` (no N+1).
    """
    cv_vector = select(CV.embedding).where(CV.id == cv_id).scalar_subquery()
    distance = JobOffer.embedding.cosine_distance(cv_vector)
    query = (
        select(JobOffer, (1 - distance).label("similarity"))
        .options(joinedload(JobOffer.company))
        .where(
            JobOffer.embedding.is_not(None),
            JobOffer.expired_at.is_(None),
            visible_offers(private),
        )
        .order_by(distance, JobOffer.id)
        .limit(limit)
    )
    if real_only:
        query = query.where(JobOffer.source.not_in(PUBLIC_SOURCES))
    rows = (await session.execute(query)).all()
    return [(offer, float(similarity)) for offer, similarity in rows]


async def similarity_for_offer(session: AsyncSession, cv_id: int, offer_id: int) -> float | None:
    """Cosine similarity of one CV-offer pair; None if either vector is missing."""
    cv_vector = select(CV.embedding).where(CV.id == cv_id).scalar_subquery()
    query = select(1 - JobOffer.embedding.cosine_distance(cv_vector)).where(
        JobOffer.id == offer_id, JobOffer.embedding.is_not(None)
    )
    value = (await session.execute(query)).scalar_one_or_none()
    return None if value is None else float(value)
