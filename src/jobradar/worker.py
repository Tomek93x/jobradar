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
from jobradar.queue import EMBED_CVS, EMBED_OFFERS

logger = logging.getLogger(__name__)

RETRY_BASE_DELAY_SECONDS = 15


async def startup(ctx: dict[str, Any]) -> None:
    ctx["provider"] = create_embedding_provider(get_settings())
    ctx["sessionmaker"] = get_sessionmaker()


async def shutdown(ctx: dict[str, Any]) -> None:
    await ctx["provider"].aclose()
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


class WorkerSettings:
    functions: ClassVar[list[Function]] = [
        func(embed_offers, name=EMBED_OFFERS),
        func(embed_cvs, name=EMBED_CVS),
    ]
    on_startup = startup
    on_shutdown = shutdown
    redis_settings = RedisSettings.from_dsn(get_settings().redis_url)
    max_tries = 5
