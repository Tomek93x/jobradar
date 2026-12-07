"""arq worker: `arq jobradar.worker.WorkerSettings`."""

import logging
from collections.abc import Sequence
from typing import Any, ClassVar

from arq import Retry
from arq.connections import RedisSettings
from arq.worker import Function, func

from jobradar.config import get_settings
from jobradar.db.session import get_engine, get_sessionmaker
from jobradar.embeddings import EmbeddingError, create_embedding_provider
from jobradar.embeddings.indexing import embed_pending_cvs, embed_pending_offers
from jobradar.llm import create_match_scorer
from jobradar.queue import ASSESS_MATCH, EMBED_CVS, EMBED_OFFERS
from jobradar.services.assessment import assess_pair

logger = logging.getLogger(__name__)

RETRY_BASE_DELAY_SECONDS = 15


async def startup(ctx: dict[str, Any]) -> None:
    settings = get_settings()
    ctx["provider"] = create_embedding_provider(settings)
    ctx["scorer"] = create_match_scorer(settings)
    ctx["sessionmaker"] = get_sessionmaker()


async def shutdown(ctx: dict[str, Any]) -> None:
    await ctx["provider"].aclose()
    await ctx["scorer"].aclose()
    await get_engine().dispose()


async def _run(ctx: dict[str, Any], embed: Any, ids: Sequence[int] | None) -> int:
    try:
        async with ctx["sessionmaker"]() as session:
            written: int = await embed(session, ctx["provider"], ids=ids)
            return written
    except EmbeddingError as exc:
        if exc.retryable:
            # Linear backoff: 15s, 30s, 45s, ... until WorkerSettings.max_tries.
            raise Retry(defer=ctx["job_try"] * RETRY_BASE_DELAY_SECONDS) from exc
        raise


async def embed_offers(ctx: dict[str, Any], offer_ids: list[int] | None = None) -> int:
    """Embed offers without a vector; `offer_ids=None` means all of them."""
    return await _run(ctx, embed_pending_offers, offer_ids)


async def embed_cvs(ctx: dict[str, Any], cv_ids: list[int] | None = None) -> int:
    """Embed CVs without a vector; `cv_ids=None` means all of them."""
    return await _run(ctx, embed_pending_cvs, cv_ids)


async def assess_match(
    ctx: dict[str, Any], cv_id: int, offer_id: int, reservation_id: int
) -> int | None:
    """LLM assessment of one CV-offer pair; returns the stored score.

    Not retried by arq: the scorer already retries transient errors, and a failed job releases
    its quota reservation, so the user can simply click again.
    """
    async with ctx["sessionmaker"]() as session:
        match = await assess_pair(
            session,
            ctx["scorer"],
            cv_id=cv_id,
            offer_id=offer_id,
            reservation_id=reservation_id,
        )
        return match.llm_score if match is not None else None


class WorkerSettings:
    functions: ClassVar[list[Function]] = [
        func(embed_offers, name=EMBED_OFFERS),
        func(embed_cvs, name=EMBED_CVS),
        func(assess_match, name=ASSESS_MATCH, max_tries=1, timeout=120),
    ]
    on_startup = startup
    on_shutdown = shutdown
    redis_settings = RedisSettings.from_dsn(get_settings().redis_url)
    max_tries = 5
