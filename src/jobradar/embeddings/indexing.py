"""Compute and store embeddings for offers and CVs that do not have one yet."""

import logging
from collections.abc import Callable, Sequence
from typing import Any, cast

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from jobradar.embeddings.base import EmbeddingProvider
from jobradar.models import CV, JobOffer

logger = logging.getLogger(__name__)

# Offer fields that feed the embedding text; changing any of them makes the vector stale.
OFFER_TEXT_FIELDS = frozenset({"title", "description", "location", "work_mode", "seniority"})


def offer_embedding_text(offer: JobOffer) -> str:
    lines = [offer.title, f"Company: {offer.company.name}"]
    if offer.seniority:
        lines.append(f"Seniority: {offer.seniority}")
    lines.append(f"Work mode: {offer.work_mode.value}")
    if offer.location:
        lines.append(f"Location: {offer.location}")
    return "\n".join(lines) + "\n\n" + offer.description


def cv_embedding_text(cv: CV) -> str:
    return f"{cv.title}\n\n{cv.content}"


async def _embed_pending(
    session: AsyncSession,
    provider: EmbeddingProvider,
    model: type[JobOffer] | type[CV],
    to_text: Callable[[Any], str],
    *,
    ids: Sequence[int] | None,
    batch_size: int,
    options: Sequence[Any] = (),
) -> int:
    """Embed rows of `model` whose embedding is NULL (optionally only `ids`); return rows written.

    Each vector is written only if the row has not changed since it was read (same updated_at),
    so a concurrent edit is never overwritten with a vector of the old text.
    """
    written = 0
    last_id = 0
    while True:
        query = (
            select(model)
            .options(*options)
            .where(model.embedding.is_(None), model.id > last_id)
            .order_by(model.id)
            .limit(batch_size)
        )
        if ids is not None:
            query = query.where(model.id.in_(ids))
        result_rows = (await session.execute(query)).scalars().all()
        rows = cast(Sequence[JobOffer | CV], result_rows)  # select(model) is typed as Base
        if not rows:
            break
        last_id = rows[-1].id

        snapshots = [(row.id, row.updated_at, to_text(row)) for row in rows]
        vectors = await provider.embed([text for _, _, text in snapshots])

        for (row_id, updated_at, _), vector in zip(snapshots, vectors, strict=True):
            result = await session.execute(
                update(model)
                .where(
                    model.id == row_id,
                    model.updated_at == updated_at,
                    model.embedding.is_(None),
                )
                # Keep updated_at as is: the embedding is derived data, not a content change.
                .values(embedding=vector, updated_at=model.updated_at)
                .execution_options(synchronize_session=False)
            )
            written += result.rowcount  # type: ignore[attr-defined]
        await session.commit()
        # Loaded objects still hold embedding=None; expire them so later reads see the vector.
        # Rows changed concurrently were skipped: their own job will embed the new text.
        for row in rows:
            session.expire(row)

    logger.info("Embedded %d %s rows", written, model.__tablename__)
    return written


async def embed_pending_offers(
    session: AsyncSession,
    provider: EmbeddingProvider,
    *,
    ids: Sequence[int] | None = None,
    batch_size: int = 50,
) -> int:
    return await _embed_pending(
        session,
        provider,
        JobOffer,
        offer_embedding_text,
        ids=ids,
        batch_size=batch_size,
        options=[selectinload(JobOffer.company)],
    )


async def embed_pending_cvs(
    session: AsyncSession,
    provider: EmbeddingProvider,
    *,
    ids: Sequence[int] | None = None,
    batch_size: int = 50,
) -> int:
    return await _embed_pending(
        session, provider, CV, cv_embedding_text, ids=ids, batch_size=batch_size
    )


async def reset_embeddings(session: AsyncSession) -> tuple[int, int]:
    """Clear all offer and CV vectors (e.g. after switching provider or model).

    Returns (offers, cvs) reset. updated_at is kept: the content itself did not change.
    """
    counts = []
    for model in (JobOffer, CV):
        result = await session.execute(
            update(model)
            .where(model.embedding.is_not(None))
            .values(embedding=None, updated_at=model.updated_at)
            .execution_options(synchronize_session=False)
        )
        counts.append(result.rowcount)  # type: ignore[attr-defined]
    await session.commit()
    return counts[0], counts[1]
