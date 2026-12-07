"""AI assessment from the offer page: arq job + HTMX polling."""

import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from jobradar import worker
from jobradar.config import Settings
from jobradar.embeddings import FakeEmbeddingProvider
from jobradar.embeddings.indexing import embed_pending_cvs, embed_pending_offers
from jobradar.llm import AssessmentResult, FakeMatchScorer, LLMError
from jobradar.models import CV, LlmUsage, MatchResult, User
from jobradar.queue import ASSESS_MATCH
from tests.conftest import FakeJobQueue, login_as
from tests.factories import make_company, make_offer, make_user_with_cv


async def setup_pair(client: AsyncClient, session: AsyncSession) -> tuple[int, int]:
    cv = await make_user_with_cv(session)
    offer = await make_offer(
        session, await make_company(session), description="Python, FastAPI, Kubernetes."
    )
    cv_id, offer_id, user_id = cv.id, offer.id, cv.user_id
    provider = FakeEmbeddingProvider()
    await embed_pending_offers(session, provider)
    await embed_pending_cvs(session, provider)
    login_as(client, user_id)
    return cv_id, offer_id


def url(cv_id: int, offer_id: int) -> str:
    return f"/app/cvs/{cv_id}/offers/{offer_id}/assessment"


async def owner_id(session: AsyncSession, cv_id: int) -> int:
    return (await session.execute(select(CV.user_id).where(CV.id == cv_id))).scalar_one()


async def usage_rows(session: AsyncSession) -> int:
    return (await session.execute(select(func.count(LlmUsage.id)))).scalar_one()


def poll_url(html: str) -> str:
    match = re.search(r'hx-get="([^"]+)"', html)
    assert match, html
    return match.group(1).replace("&amp;", "&")


def worker_ctx(session: AsyncSession, scorer: Any) -> dict[str, Any]:
    @asynccontextmanager
    async def sessionmaker() -> AsyncIterator[AsyncSession]:
        yield session

    return {"sessionmaker": sessionmaker, "scorer": scorer}


async def run_queued_job(session: AsyncSession, queue: FakeJobQueue, scorer: Any) -> Any:
    function, args = queue.jobs[-1]
    assert function == ASSESS_MATCH
    return await worker.assess_match(worker_ctx(session, scorer), *args)


# --- the happy path ---


async def test_offer_page_shows_assess_button_and_quota(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    cv_id, offer_id = await setup_pair(client, db_session)

    html = (await client.get(f"/app/cvs/{cv_id}/offers/{offer_id}")).text

    assert "Oceń AI" in html
    assert f'hx-post="http://test{url(cv_id, offer_id)}"' in html
    assert "Pozostało ocen na dziś: 10 z 10" in html


async def test_click_enqueues_job_then_polling_shows_result(
    client: AsyncClient,
    db_session: AsyncSession,
    job_queue: FakeJobQueue,
    match_scorer: FakeMatchScorer,
) -> None:
    cv_id, offer_id = await setup_pair(client, db_session)

    started = await client.post(url(cv_id, offer_id))

    assert started.status_code == 200
    assert 'aria-busy="true"' in started.text  # spinner
    assert 'hx-trigger="load delay:2s"' in started.text
    assert job_queue.jobs[0][0] == ASSESS_MATCH
    assert job_queue.jobs[0][1][:2] == (cv_id, offer_id)
    assert job_queue.job_ids[0].startswith(f"assess:{cv_id}:{offer_id}:")
    assert await usage_rows(db_session) == 1  # quota reserved up front
    assert match_scorer.calls == []  # nothing called in the request itself

    still_pending = await client.get(poll_url(started.text))
    assert 'aria-busy="true"' in still_pending.text
    assert "poll=2" in still_pending.text

    score = await run_queued_job(db_session, job_queue, match_scorer)
    done = await client.get(poll_url(still_pending.text))

    assert score == 67  # python + fastapi of python, fastapi, kubernetes
    assert "hx-trigger" not in done.text  # polling stops
    assert "67" in done.text and "Mocne strony" in done.text and "Braki w CV" in done.text
    assert "CV does not mention kubernetes" in done.text
    usage = (await db_session.execute(select(LlmUsage))).scalar_one()
    assert usage.model == "fake-scorer" and usage.input_tokens is not None


async def test_cached_assessment_is_returned_immediately(
    client: AsyncClient,
    db_session: AsyncSession,
    job_queue: FakeJobQueue,
    match_scorer: FakeMatchScorer,
) -> None:
    cv_id, offer_id = await setup_pair(client, db_session)
    await client.post(url(cv_id, offer_id))
    await run_queued_job(db_session, job_queue, match_scorer)

    again = await client.post(url(cv_id, offer_id))

    assert "Mocne strony" in again.text
    assert len(job_queue.jobs) == 1  # no new job
    assert await usage_rows(db_session) == 1  # no new charge


async def test_double_click_runs_one_job_and_charges_once(
    client: AsyncClient, db_session: AsyncSession, job_queue: FakeJobQueue
) -> None:
    cv_id, offer_id = await setup_pair(client, db_session)

    first = await client.post(url(cv_id, offer_id))
    second = await client.post(url(cv_id, offer_id))

    assert 'aria-busy="true"' in first.text and 'aria-busy="true"' in second.text
    assert len(job_queue.jobs) == 1
    assert await usage_rows(db_session) == 1


# --- failures ---


class FailingScorer(FakeMatchScorer):
    async def assess(self, cv_text: str, offer_text: str) -> AssessmentResult:
        raise LLMError("overloaded", retryable=True)


async def test_failed_job_shows_error_and_releases_quota(
    client: AsyncClient, db_session: AsyncSession, job_queue: FakeJobQueue
) -> None:
    cv_id, offer_id = await setup_pair(client, db_session)
    started = await client.post(url(cv_id, offer_id))

    with pytest.raises(LLMError):
        await run_queued_job(db_session, job_queue, FailingScorer())
    job_queue.states[job_queue.job_ids[0]] = "failed"
    result = await client.get(poll_url(started.text))

    assert "Nie udało się uzyskać oceny AI" in result.text
    assert "Spróbuj ponownie" in result.text
    assert "hx-trigger" not in result.text
    assert await usage_rows(db_session) == 0


async def test_polling_gives_up_after_max_polls(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    cv_id, offer_id = await setup_pair(client, db_session)
    started = await client.post(url(cv_id, offer_id))
    last_poll = poll_url(started.text).replace("poll=1", "poll=60")

    response = await client.get(last_poll)

    assert "trwa dłużej niż zwykle" in response.text


async def test_queue_outage_shows_error_and_releases_quota(
    client: AsyncClient, db_session: AsyncSession, job_queue: FakeJobQueue
) -> None:
    cv_id, offer_id = await setup_pair(client, db_session)
    job_queue.fail_enqueue = True

    response = await client.post(url(cv_id, offer_id))

    assert "Kolejka zadań jest chwilowo niedostępna" in response.text
    assert await usage_rows(db_session) == 0


async def test_daily_limit_blocks_new_assessments(
    client: AsyncClient,
    db_session: AsyncSession,
    job_queue: FakeJobQueue,
    app_settings: Settings,
) -> None:
    app_settings.llm_daily_limit_per_ip = 0
    cv_id, offer_id = await setup_pair(client, db_session)

    response = await client.post(url(cv_id, offer_id))

    assert "Wykorzystano dzienny limit ocen AI" in response.text
    assert job_queue.jobs == []


# --- worker ---


async def test_worker_reuses_current_assessment_without_charging(
    client: AsyncClient,
    db_session: AsyncSession,
    job_queue: FakeJobQueue,
    match_scorer: FakeMatchScorer,
) -> None:
    cv_id, offer_id = await setup_pair(client, db_session)
    await client.post(url(cv_id, offer_id))
    _, args = job_queue.jobs[0]
    await worker.assess_match(worker_ctx(db_session, match_scorer), *args)
    # A second reservation for the same pair (e.g. a duplicate job that slipped through).
    extra = LlmUsage(user_id=await owner_id(db_session, cv_id), quota_key="k", model="m")
    db_session.add(extra)
    await db_session.flush()

    score = await worker.assess_match(
        worker_ctx(db_session, match_scorer), cv_id, offer_id, extra.id
    )

    assert score == 67
    assert len(match_scorer.calls) == 1
    assert await usage_rows(db_session) == 1
    assert (await db_session.execute(select(func.count(MatchResult.id)))).scalar_one() == 1


async def test_worker_handles_deleted_offer(
    client: AsyncClient, db_session: AsyncSession, match_scorer: FakeMatchScorer
) -> None:
    cv_id, _ = await setup_pair(client, db_session)
    reservation = LlmUsage(user_id=await owner_id(db_session, cv_id), quota_key="k", model="m")
    db_session.add(reservation)
    await db_session.flush()

    score = await worker.assess_match(
        worker_ctx(db_session, match_scorer), cv_id, 999_999, reservation.id
    )

    assert score is None
    assert await usage_rows(db_session) == 0


# --- authorization ---


async def test_assessment_endpoints_are_owner_only(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    _, offer_id = await setup_pair(client, db_session)
    other = CV(user=User(email="x@example.com", full_name="X"), title="T", content="C")
    db_session.add(other)
    await db_session.flush()

    assert (await client.post(url(other.id, offer_id))).status_code == 404
    assert (await client.get(url(other.id, offer_id), params={"job": "j"})).status_code == 404


async def test_htmx_request_without_session_gets_hx_redirect(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    cv_id, offer_id = await setup_pair(client, db_session)
    client.cookies.clear()

    response = await client.post(url(cv_id, offer_id), headers={"HX-Request": "true"})

    assert response.status_code == 200
    assert response.headers["HX-Redirect"].endswith("/")
