"""Enqueueing background jobs from the API, behind a small interface that tests can replace."""

import logging
from typing import Any, Protocol

from arq.connections import ArqRedis
from fastapi import Request

logger = logging.getLogger(__name__)

# Job names shared by the API (producer) and the worker (consumer).
EMBED_OFFERS = "embed_offers"
EMBED_CVS = "embed_cvs"


class JobQueue(Protocol):
    async def enqueue(self, function: str, *args: Any) -> None: ...


class ArqJobQueue:
    def __init__(self, redis: ArqRedis) -> None:
        self._redis = redis

    async def enqueue(self, function: str, *args: Any) -> None:
        # Best effort: the data is already committed, and rows left without an embedding
        # are picked up later by `jobradar embed`. A Redis outage must not fail the request.
        try:
            await self._redis.enqueue_job(function, *args)
        except Exception:
            logger.warning("Could not enqueue job %s%r", function, args, exc_info=True)


def get_job_queue(request: Request) -> JobQueue:
    """FastAPI dependency; the queue is created in the app lifespan."""
    queue: JobQueue = request.app.state.job_queue
    return queue
