import re
from datetime import UTC, datetime

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from jobradar.config import Settings
from jobradar.embeddings import FakeEmbeddingProvider
from jobradar.embeddings.indexing import embed_pending_cvs, embed_pending_offers
from jobradar.llm import FakeMatchScorer
from jobradar.matching_scale import match_level, match_percent
from jobradar.models import CV, JobOffer, MatchResult, User
from jobradar.queue import EMBED_CVS
from jobradar.services.assessment import input_hash_for
from tests.conftest import FakeJobQueue, QueryCounter
from tests.factories import make_company, make_offer, make_user_with_cv
from tests.test_web_auth import login_demo

# --- scale ---


@pytest.mark.parametrize(
    ("similarity", "expected"),
    [(0.5, 0), (0.70, 0), (0.80, 50), (0.87, 85), (0.90, 100), (0.95, 100)],
)
def test_match_percent_stretches_and_clamps(similarity: float, expected: int) -> None:
    assert match_percent(similarity, 0.70, 0.90) == expected


def test_match_level_thresholds() -> None:
    assert [match_level(p).key for p in (100, 75, 74, 55, 54, 35, 34, 0)] == [
        "high", "high", "good", "good", "mid", "mid", "low", "low",
    ]  # fmt: skip
    with pytest.raises(ValueError):
        match_percent(0.5, 0.9, 0.7)


# --- pages ---


@pytest.fixture(autouse=True)
def wide_scale(app_settings: Settings) -> None:
    # The fake provider's similarities are far below Gemini's band; use the full range.
    app_settings.similarity_scale_low, app_settings.similarity_scale_high = 0.0, 1.0


async def setup_demo(session: AsyncSession, offers: int = 3) -> CV:
    cv = await make_user_with_cv(session)
    company = await make_company(session)
    titles = ["Python FastAPI PostgreSQL Developer", "Data Analyst SQL", "Unity Game Artist"]
    for i in range(offers):
        title = titles[i] if i < len(titles) else f"Backend Developer {i}"
        await make_offer(session, company, title=title, description=f"{title}. Python.")
    provider = FakeEmbeddingProvider()
    await embed_pending_offers(session, provider)
    await embed_pending_cvs(session, provider)
    await session.refresh(cv)
    return cv


async def test_dashboard_redirects_to_first_cv(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    cv = await setup_demo(db_session)
    await login_demo(client)

    response = await client.get("/app")

    assert response.status_code == 303
    assert response.headers["location"].endswith(f"/app/cvs/{cv.id}")


async def test_cv_page_lists_matches_with_readable_scale(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    cv = await setup_demo(db_session)
    await login_demo(client)

    response = await client.get(f"/app/cvs/{cv.id}")

    assert response.status_code == 200
    html = response.text
    assert "Backend CV" in html  # the CV itself
    positions = [
        html.index(t) for t in ("Python FastAPI PostgreSQL Developer", "Unity Game Artist")
    ]
    assert positions == sorted(positions)  # best match first
    percents = [int(p) for p in re.findall(r'class="score-value level-\w+">(\d+)%', html)]
    assert len(percents) == 3
    assert percents == sorted(percents, reverse=True)
    assert all(0 <= p <= 100 for p in percents)
    assert "Acme" in html and "zdalnie" in html


async def store_assessment(
    session: AsyncSession, scorer: FakeMatchScorer, cv: CV, offer: JobOffer, score: int = 81
) -> MatchResult:
    await session.refresh(offer, ["company"])
    match = MatchResult(
        cv_id=cv.id,
        offer_id=offer.id,
        similarity=0.5,
        llm_score=score,
        llm_strengths=["Zna FastAPI"],
        llm_gaps=["Brak Kubernetes"],
        llm_rationale="Dobre dopasowanie.",
        llm_model="fake",
        llm_input_hash=input_hash_for(scorer.model, cv, offer),
        scored_at=datetime.now(UTC),
    )
    session.add(match)
    await session.flush()
    return match


async def test_cv_page_shows_current_ai_score_only(
    client: AsyncClient, db_session: AsyncSession, match_scorer: FakeMatchScorer
) -> None:
    cv = await setup_demo(db_session, offers=2)
    offer = (await db_session.execute(select(JobOffer).order_by(JobOffer.id))).scalars().first()
    assert offer is not None
    match = await store_assessment(db_session, match_scorer, cv, offer, score=77)
    await login_demo(client)

    page = await client.get(f"/app/cvs/{cv.id}")
    assert page.text.count("ai-badge") == 1
    assert "AI 77/100" in page.text

    match.llm_input_hash = "stale"  # e.g. the offer text changed since the assessment
    await db_session.flush()
    page = await client.get(f"/app/cvs/{cv.id}")
    assert "ai-badge" not in page.text


async def test_cv_page_query_count_does_not_grow_with_offers(
    client: AsyncClient, db_session: AsyncSession, query_counter: QueryCounter
) -> None:
    cv = await setup_demo(db_session, offers=3)
    await login_demo(client)

    counts = []
    for extra in (0, 9):
        for i in range(extra):
            await make_offer(db_session, await make_company(db_session, f"Extra {i}"))
        await embed_pending_offers(db_session, FakeEmbeddingProvider())
        db_session.expunge_all()
        query_counter.reset()
        response = await client.get(f"/app/cvs/{cv.id}")
        assert response.status_code == 200
        counts.append(len(query_counter.selects))

    assert counts[0] == counts[1]


async def test_cv_without_embedding_shows_progress_and_enqueues(
    client: AsyncClient, db_session: AsyncSession, job_queue: FakeJobQueue
) -> None:
    cv = await make_user_with_cv(db_session)
    await login_demo(client)

    response = await client.get(f"/app/cvs/{cv.id}")

    assert response.status_code == 200
    assert "Analizujemy Twoje CV" in response.text
    assert 'hx-trigger="every 3s"' in response.text
    assert job_queue.jobs == [(EMBED_CVS, ([cv.id],))]


async def test_cannot_open_someone_elses_cv(client: AsyncClient, db_session: AsyncSession) -> None:
    await setup_demo(db_session)
    other = User(email="other@example.com", full_name="Other")
    other_cv = CV(user=other, title="Other CV", content="Secret")
    db_session.add(other_cv)
    await db_session.flush()
    await login_demo(client)

    assert (await client.get(f"/app/cvs/{other_cv.id}")).status_code == 404


async def test_offer_detail_page(client: AsyncClient, db_session: AsyncSession) -> None:
    cv = await setup_demo(db_session)
    offer = await make_offer(db_session, await make_company(db_session, "Globex"), title="Lead Dev")
    offer.salary_min, offer.salary_max, offer.salary_currency = 20000, 30000, "PLN"
    offer.location = "Gdańsk"
    cv_id, offer_id = cv.id, offer.id  # objects are expired by the embedding run below
    await embed_pending_offers(db_session, FakeEmbeddingProvider())
    await login_demo(client)

    response = await client.get(f"/app/cvs/{cv_id}/offers/{offer_id}")

    assert response.status_code == 200
    html = response.text
    for expected in ("Lead Dev", "Globex", "Gdańsk", "PLN", "Build async APIs", "Ocena AI"):
        assert expected in html, expected
    assert re.search(r'class="score-value level-\w+">\d+%', html)


async def test_offer_detail_shows_stored_assessment(
    client: AsyncClient, db_session: AsyncSession, match_scorer: FakeMatchScorer
) -> None:
    cv = await setup_demo(db_session, offers=1)
    offer = await make_offer(db_session, await make_company(db_session, "Initech"))
    await embed_pending_offers(db_session, FakeEmbeddingProvider())
    await store_assessment(db_session, match_scorer, cv, offer)
    await login_demo(client)

    html = (await client.get(f"/app/cvs/{cv.id}/offers/{offer.id}")).text

    for expected in ("81", "Zna FastAPI", "Brak Kubernetes", "Dobre dopasowanie."):
        assert expected in html, expected


async def test_offer_detail_unknown_offer_404(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    cv = await setup_demo(db_session, offers=1)
    await login_demo(client)
    assert (await client.get(f"/app/cvs/{cv.id}/offers/999999")).status_code == 404


async def test_pages_require_login(client: AsyncClient, db_session: AsyncSession) -> None:
    cv = await setup_demo(db_session, offers=1)
    for path in (f"/app/cvs/{cv.id}", f"/app/cvs/{cv.id}/offers/1"):
        response = await client.get(path)
        assert response.status_code == 303, path
        assert response.headers["location"].endswith("/")


async def test_user_without_cv_sees_empty_dashboard(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    db_session.add(User(email="new@example.com", full_name="Nowa", is_demo=True))
    await db_session.flush()
    await login_demo(client)

    response = await client.get("/app")

    assert response.status_code == 200
    assert "Nie masz jeszcze żadnego CV" in response.text
