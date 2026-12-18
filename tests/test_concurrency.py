"""Concurrency: parallel requests must not overspend the LLM quota or exceed the call limit.

Unlike the rest of the suite, these tests commit for real on separate connections (a rolled
back shared transaction cannot show races), and clean up after themselves.
"""

import asyncio
from collections.abc import AsyncIterator, Callable

import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from jobradar.embeddings import FakeEmbeddingProvider
from jobradar.embeddings.indexing import embed_pending_cvs, embed_pending_offers
from jobradar.llm import AssessmentResult, FakeMatchScorer
from jobradar.models import CV, Company, JobOffer, LlmUsage, User
from jobradar.services.assessment import (
    QuotaExceededError,
    QuotaSubject,
    assess_top_matches,
    reserve_quota,
)
from tests.factories import make_offer

Sessions = Callable[[], AsyncSession]


@pytest.fixture
async def sessions(migrated_database: str) -> AsyncIterator[Sessions]:
    """Independent sessions with real commits; all rows created by the test are removed."""
    engine = create_async_engine(migrated_database, poolclass=NullPool)
    yield async_sessionmaker(engine, expire_on_commit=False)
    async with engine.begin() as conn:
        # Usage rows outlive their user (SET NULL); CVs cascade with users; offers reference
        # companies with RESTRICT.
        await conn.execute(delete(LlmUsage))
        await conn.execute(delete(JobOffer))
        await conn.execute(delete(Company))
        await conn.execute(delete(User))
    await engine.dispose()


async def make_user(sessions: Sessions) -> int:
    async with sessions() as session:
        user = User(email="race@example.com", full_name="Race", is_demo=True)
        session.add(user)
        await session.commit()
        return user.id


async def try_reserve(sessions: Sessions, subject: QuotaSubject) -> bool:
    async with sessions() as session:
        try:
            await reserve_quota(session, subject, "m", 1)
        except QuotaExceededError:
            return False
        return True


async def test_parallel_reservations_never_exceed_the_limit(sessions: Sessions) -> None:
    user_id = await make_user(sessions)
    subject = QuotaSubject("ip:192.0.2.10", user_id, limit=3)

    granted = await asyncio.gather(*(try_reserve(sessions, subject) for _ in range(10)))

    assert sum(granted) == 3
    async with sessions() as session:
        stored = await session.scalar(
            select(func.count(LlmUsage.id)).where(LlmUsage.quota_key == subject.key)
        )
    assert stored == 3


async def test_parallel_reservations_for_different_ips_do_not_block_each_other(
    sessions: Sessions,
) -> None:
    user_id = await make_user(sessions)
    subjects = [QuotaSubject(f"ip:192.0.2.{n}", user_id, limit=1) for n in range(5)]

    granted = await asyncio.gather(*(try_reserve(sessions, s) for s in subjects * 2))

    assert sum(granted) == 5  # each IP gets exactly its one call


class SlowScorer(FakeMatchScorer):
    """Records how many assessments run at the same time."""

    def __init__(self) -> None:
        super().__init__()
        self.running = 0
        self.peak = 0

    async def assess(self, cv_text: str, offer_text: str) -> AssessmentResult:
        self.running += 1
        self.peak = max(self.peak, self.running)
        try:
            await asyncio.sleep(0.02)
            return await super().assess(cv_text, offer_text)
        finally:
            self.running -= 1


async def test_parallel_llm_calls_are_capped_and_the_quota_holds(sessions: Sessions) -> None:
    user_id = await make_user(sessions)
    async with sessions() as session:
        cv = CV(user_id=user_id, title="CV", content="Python, FastAPI, PostgreSQL")
        session.add(cv)
        company = Company(name="Race Corp")
        session.add(company)
        await session.flush()
        for n in range(8):
            await make_offer(session, company, title=f"Offer {n}", description=f"Python {n}")
        await session.commit()
        cv_id = cv.id  # read before embedding: it expires the processed rows
        provider = FakeEmbeddingProvider()
        await embed_pending_offers(session, provider)
        await embed_pending_cvs(session, provider)

    scorer = SlowScorer()
    subject = QuotaSubject("ip:192.0.2.99", user_id, limit=10)

    async def request(limit: int) -> int:
        async with sessions() as session:
            cv = await session.get(CV, cv_id)
            assert cv is not None
            try:
                await assess_top_matches(
                    session,
                    scorer,
                    cv,
                    limit=limit,
                    subject=subject,
                    max_concurrency=2,
                    private=True,
                )
            except QuotaExceededError:
                return 0
            return limit

    # Two users click at the same time: 8 + 8 new calls would need 16 of the 10 allowed.
    outcomes = await asyncio.gather(request(8), request(8))

    assert sorted(outcomes) == [0, 8]  # one request is served, the other is refused whole
    assert scorer.peak == 2  # never more than max_concurrency calls in flight
    assert len(scorer.calls) == 8
