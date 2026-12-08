from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from datetime import timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from arq import Retry
from arq.jobs import Job, JobStatus
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from jobradar import cli, worker
from jobradar.embeddings import EmbeddingError, FakeEmbeddingProvider
from jobradar.embeddings.indexing import (
    cv_embedding_text,
    embed_pending_cvs,
    embed_pending_offers,
    offer_embedding_text,
    reset_embeddings,
)
from jobradar.models import CV, JobOffer
from jobradar.queue import (
    ASSESS_MATCH,
    EMBED_CVS,
    EMBED_OFFERS,
    PREPARE_INTERVIEW,
    ArqJobQueue,
)
from tests.factories import make_company, make_offer, make_user_with_cv, unit_vector


async def offers_without_embedding(session: AsyncSession) -> list[str]:
    query = select(JobOffer.title).where(JobOffer.embedding.is_(None)).order_by(JobOffer.id)
    return list((await session.execute(query)).scalars())


# --- embedding text ---


async def test_offer_embedding_text_contains_key_fields(db_session: AsyncSession) -> None:
    offer = await make_offer(db_session, await make_company(db_session, "Acme"))
    offer.seniority, offer.location = "senior", "Kraków"

    text = offer_embedding_text(offer)

    for expected in ("Python Developer", "Company: Acme", "senior", "remote", "Kraków", "FastAPI"):
        assert expected in text


async def test_cv_embedding_text(db_session: AsyncSession) -> None:
    cv = await make_user_with_cv(db_session)
    assert cv_embedding_text(cv) == "Backend CV\n\nPython, FastAPI, PostgreSQL"


# --- indexing service ---


async def test_embed_pending_offers_fills_missing_vectors_in_batches(
    db_session: AsyncSession,
) -> None:
    company = await make_company(db_session)
    for i in range(5):
        await make_offer(db_session, company, title=f"offer {i}")
    await make_offer(db_session, company, title="already", embedding=unit_vector(0))
    provider = FakeEmbeddingProvider()

    written = await embed_pending_offers(db_session, provider, batch_size=2)

    assert written == 5
    assert [len(batch) for batch in provider.calls] == [2, 2, 1]
    assert await offers_without_embedding(db_session) == []
    already = (
        await db_session.execute(select(JobOffer).where(JobOffer.title == "already"))
    ).scalar_one()
    assert already.embedding is not None
    assert list(already.embedding) == unit_vector(0)  # untouched


async def test_embed_pending_offers_only_given_ids(db_session: AsyncSession) -> None:
    company = await make_company(db_session)
    first = await make_offer(db_session, company, title="first")
    await make_offer(db_session, company, title="second")

    written = await embed_pending_offers(db_session, FakeEmbeddingProvider(), ids=[first.id])

    assert written == 1
    assert await offers_without_embedding(db_session) == ["second"]


async def test_embedding_does_not_change_updated_at(db_session: AsyncSession) -> None:
    offer = await make_offer(db_session, await make_company(db_session))
    await db_session.refresh(offer)
    before = offer.updated_at

    await embed_pending_offers(db_session, FakeEmbeddingProvider())

    await db_session.refresh(offer)
    assert offer.updated_at == before
    assert offer.embedding is not None


class EditingDuringEmbedProvider(FakeEmbeddingProvider):
    """Simulates a user editing the offer while the provider call is in flight."""

    def __init__(self, session: AsyncSession, offer_id: int) -> None:
        super().__init__()
        self._session = session
        self._offer_id = offer_id

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        await self._session.execute(
            update(JobOffer)
            .where(JobOffer.id == self._offer_id)
            .values(
                description="edited",
                updated_at=JobOffer.updated_at + timedelta(seconds=1),
            )
        )
        return await super().embed(texts)


async def test_concurrent_edit_is_not_overwritten_with_stale_vector(
    db_session: AsyncSession,
) -> None:
    offer = await make_offer(db_session, await make_company(db_session))
    title = offer.title  # the object is expired by the call below

    written = await embed_pending_offers(
        db_session, EditingDuringEmbedProvider(db_session, offer.id)
    )

    assert written == 0
    assert await offers_without_embedding(db_session) == [title]


async def test_embed_pending_cvs(db_session: AsyncSession) -> None:
    cv = await make_user_with_cv(db_session)

    written = await embed_pending_cvs(db_session, FakeEmbeddingProvider())

    assert written == 1
    await db_session.refresh(cv)
    assert cv.embedding is not None


async def test_vectors_are_stored_with_full_dimension(db_session: AsyncSession) -> None:
    await make_user_with_cv(db_session)
    await embed_pending_cvs(db_session, FakeEmbeddingProvider())

    stored = (await db_session.execute(select(CV.embedding))).scalar_one()
    assert stored is not None
    assert len(stored) == FakeEmbeddingProvider().dimensions


# --- arq tasks ---


def worker_ctx(session: AsyncSession, provider: Any, job_try: int = 1) -> dict[str, Any]:
    @asynccontextmanager
    async def sessionmaker() -> AsyncIterator[AsyncSession]:
        yield session

    return {"sessionmaker": sessionmaker, "provider": provider, "job_try": job_try}


async def test_worker_embed_offers_task(db_session: AsyncSession) -> None:
    company = await make_company(db_session)
    await make_offer(db_session, company)

    written = await worker.embed_offers(worker_ctx(db_session, FakeEmbeddingProvider()))

    assert written == 1


async def test_worker_embed_cvs_task_with_ids(db_session: AsyncSession) -> None:
    cv = await make_user_with_cv(db_session)

    written = await worker.embed_cvs(worker_ctx(db_session, FakeEmbeddingProvider()), [cv.id])

    assert written == 1


class FailingProvider(FakeEmbeddingProvider):
    def __init__(self, retryable: bool) -> None:
        super().__init__()
        self.retryable = retryable

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        raise EmbeddingError("provider down", retryable=self.retryable)


async def test_worker_retries_with_backoff_on_retryable_error(db_session: AsyncSession) -> None:
    await make_offer(db_session, await make_company(db_session))
    ctx = worker_ctx(db_session, FailingProvider(retryable=True), job_try=3)

    with pytest.raises(Retry) as exc_info:
        await worker.embed_offers(ctx)

    assert exc_info.value.defer_score == 3 * worker.RETRY_BASE_DELAY_SECONDS * 1000


async def test_worker_fails_fast_on_permanent_error(db_session: AsyncSession) -> None:
    await make_offer(db_session, await make_company(db_session))

    with pytest.raises(EmbeddingError):
        await worker.embed_offers(worker_ctx(db_session, FailingProvider(retryable=False)))


def test_worker_settings_register_jobs() -> None:
    names = {f.name for f in worker.WorkerSettings.functions}
    assert names == {EMBED_OFFERS, EMBED_CVS, ASSESS_MATCH, PREPARE_INTERVIEW}


# --- queue adapter ---


class RecordingRedis:
    """Mimics ArqRedis.enqueue_job: returns None for an already known job id."""

    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.jobs: list[tuple[str, tuple[Any, ...], str | None]] = []

    async def enqueue_job(self, function: str, *args: Any, _job_id: str | None = None) -> object:
        if self.fail:
            raise ConnectionError("redis down")
        if _job_id is not None and any(job_id == _job_id for *_, job_id in self.jobs):
            return None
        self.jobs.append((function, args, _job_id))
        return object()


async def test_arq_job_queue_enqueues() -> None:
    redis = RecordingRedis()
    queue = ArqJobQueue(redis)  # type: ignore[arg-type]

    assert await queue.enqueue(EMBED_OFFERS, [1]) == "enqueued"
    assert await queue.enqueue(ASSESS_MATCH, 1, 2, 3, job_id="assess:x") == "enqueued"
    assert await queue.enqueue(ASSESS_MATCH, 1, 2, 4, job_id="assess:x") == "duplicate"
    assert redis.jobs == [(EMBED_OFFERS, ([1],), None), (ASSESS_MATCH, (1, 2, 3), "assess:x")]


async def test_arq_job_queue_reports_redis_errors(caplog: pytest.LogCaptureFixture) -> None:
    queue = ArqJobQueue(RecordingRedis(fail=True))  # type: ignore[arg-type]
    assert await queue.enqueue(EMBED_OFFERS, [1]) == "failed"
    assert "Could not enqueue" in caplog.text


@pytest.mark.parametrize(
    ("status", "success", "expected"),
    [
        (JobStatus.queued, None, "pending"),
        (JobStatus.deferred, None, "pending"),
        (JobStatus.in_progress, None, "pending"),
        (JobStatus.complete, True, "done"),
        (JobStatus.complete, False, "failed"),
        (JobStatus.not_found, None, "unknown"),
    ],
)
async def test_arq_job_state_mapping(
    monkeypatch: pytest.MonkeyPatch, status: JobStatus, success: bool | None, expected: str
) -> None:
    async def fake_status(self: Job) -> JobStatus:
        return status

    async def fake_result_info(self: Job) -> Any:
        return SimpleNamespace(success=success)

    monkeypatch.setattr(Job, "status", fake_status)
    monkeypatch.setattr(Job, "result_info", fake_result_info)

    assert await ArqJobQueue(RecordingRedis()).job_state("j") == expected  # type: ignore[arg-type]


# --- CLI ---


@pytest.mark.parametrize(
    ("argv", "expected"),
    [
        (["embed"], ["enqueue"]),
        (["embed", "--sync"], ["sync"]),
        (["embed", "--reset"], ["reset", "enqueue"]),
        (["embed", "--reset", "--sync"], ["reset", "sync"]),
    ],
)
def test_cli_embed_command(
    monkeypatch: pytest.MonkeyPatch, argv: list[str], expected: list[str]
) -> None:
    called: list[str] = []

    async def fake_reset() -> None:
        called.append("reset")

    async def fake_sync() -> None:
        called.append("sync")

    async def fake_enqueue() -> None:
        called.append("enqueue")

    monkeypatch.setattr(cli, "_embed_sync", fake_sync)
    monkeypatch.setattr(cli, "_embed_enqueue", fake_enqueue)
    monkeypatch.setattr(cli, "_reset_embeddings", fake_reset)
    cli.main(argv)

    assert called == expected


# --- reset ---


async def test_reset_embeddings_clears_all_vectors(db_session: AsyncSession) -> None:
    company = await make_company(db_session)
    offer = await make_offer(db_session, company, embedding=unit_vector(0))
    await make_offer(db_session, company, title="no vector yet")
    cv = await make_user_with_cv(db_session)
    await embed_pending_cvs(db_session, FakeEmbeddingProvider())
    await db_session.refresh(offer)
    updated_at = offer.updated_at

    offers, cvs = await reset_embeddings(db_session)

    assert (offers, cvs) == (1, 1)
    await db_session.refresh(offer)
    await db_session.refresh(cv)
    assert offer.embedding is None
    assert cv.embedding is None
    assert offer.updated_at == updated_at
