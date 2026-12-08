"""Background jobs from the API, behind a small interface that tests can replace."""

import logging
from typing import Any, Literal, Protocol

from arq.connections import ArqRedis
from arq.jobs import Job, JobStatus
from fastapi import Request

logger = logging.getLogger(__name__)

# Job names shared by the API (producer) and the worker (consumer).
EMBED_OFFERS = "embed_offers"
EMBED_CVS = "embed_cvs"
ASSESS_MATCH = "assess_match"
PREPARE_INTERVIEW = "prepare_interview"

EnqueueResult = Literal["enqueued", "duplicate", "failed"]
JobState = Literal["pending", "done", "failed", "unknown"]


class JobQueue(Protocol):
    async def enqueue(
        self, function: str, *args: Any, job_id: str | None = None
    ) -> EnqueueResult: ...

    async def job_state(self, job_id: str) -> JobState: ...


class ArqJobQueue:
    def __init__(self, redis: ArqRedis) -> None:
        self._redis = redis

    async def enqueue(self, function: str, *args: Any, job_id: str | None = None) -> EnqueueResult:
        # Never raises: callers decide what a failure means (embedding jobs are best effort,
        # rows without a vector are picked up later by `jobradar embed`).
        try:
            job = await self._redis.enqueue_job(function, *args, _job_id=job_id)
        except Exception:
            logger.warning("Could not enqueue job %s%r", function, args, exc_info=True)
            return "failed"
        # arq returns None when a job with this id is already queued, running or kept.
        return "enqueued" if job is not None else "duplicate"

    async def job_state(self, job_id: str) -> JobState:
        try:
            job = Job(job_id, self._redis)
            status = await job.status()
            if status in (JobStatus.deferred, JobStatus.queued, JobStatus.in_progress):
                return "pending"
            if status == JobStatus.complete:
                info = await job.result_info()
                return "done" if info is not None and info.success else "failed"
        except Exception:
            logger.warning("Could not read state of job %s", job_id, exc_info=True)
        return "unknown"


def get_job_queue(request: Request) -> JobQueue:
    """FastAPI dependency; the queue is created in the app lifespan."""
    queue: JobQueue = request.app.state.job_queue
    return queue
