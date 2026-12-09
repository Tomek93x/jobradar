"""Embedding of search queries in the API process: cached, and never fatal."""

import logging
from collections import OrderedDict

from fastapi import Request

from jobradar.embeddings import EmbeddingProvider

logger = logging.getLogger(__name__)


class QueryEmbedder:
    """Embeds short search queries with a small in-memory LRU cache.

    Paging through results or going back repeats the same query: the cache saves an API call
    each time. A failure returns None, and the search falls back to full text only.
    """

    def __init__(self, provider: EmbeddingProvider, max_entries: int = 512) -> None:
        self._provider = provider
        self._cache: OrderedDict[str, list[float]] = OrderedDict()
        self._max = max_entries

    async def embed(self, query: str) -> list[float] | None:
        key = " ".join(query.lower().split())
        if not key:
            return None
        if key in self._cache:
            self._cache.move_to_end(key)
            return self._cache[key]
        try:
            (vector,) = await self._provider.embed([key])
        except Exception:
            logger.warning("Query embedding failed; full-text search only", exc_info=True)
            return None
        self._cache[key] = vector
        if len(self._cache) > self._max:
            self._cache.popitem(last=False)
        return vector

    async def aclose(self) -> None:
        await self._provider.aclose()


def get_query_embedder(request: Request) -> QueryEmbedder:
    """FastAPI dependency; created in the app lifespan."""
    embedder: QueryEmbedder = request.app.state.query_embedder
    return embedder
