from collections.abc import Sequence
from datetime import timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from jobradar.config import Settings
from jobradar.embeddings import FakeEmbeddingProvider
from jobradar.embeddings.indexing import embed_pending_cvs, embed_pending_offers
from jobradar.llm import AssessmentResult, FakeMatchScorer, LLMError
from jobradar.models import JobOffer, LlmUsage, MatchResult, User
from jobradar.queue import EMBED_CVS
from jobradar.services.assessment import (
    QuotaExceededError,
    QuotaSubject,
    assessment_input_hash,
    get_quota,
    quota_subject_for,
    reserve_quota,
)
from tests.conftest import FakeJobQueue, login_as
from tests.factories import make_company, make_offer, make_user_with_cv

CV_SKILLS = "Python, FastAPI, PostgreSQL"  # content of the factory CV


async def setup_cv_with_offers(
    session: AsyncSession, descriptions: Sequence[str], client: AsyncClient | None = None
) -> int:
    cv = await make_user_with_cv(session)  # a demo user: quota is per client IP
    cv_id = cv.id
    if client is not None:
        login_as(client, cv.user_id)
    company = await make_company(session)
    for i, description in enumerate(descriptions):
        await make_offer(session, company, title=f"offer {i}", description=description)
    provider = FakeEmbeddingProvider()
    await embed_pending_offers(session, provider)
    await embed_pending_cvs(session, provider)
    return cv_id


THREE_OFFERS = [
    "Python, FastAPI, PostgreSQL backend.",  # fake score 100
    "Python, FastAPI, Kubernetes, Terraform.",  # 50
    "Python and Spark, Kafka, Airflow pipelines.",  # 25
]


async def assess(client: AsyncClient, cv_id: int, **params: Any) -> dict[str, Any]:
    response = await client.post(f"/cvs/{cv_id}/matches/assessments", params=params)
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


async def usage_count(session: AsyncSession) -> int:
    return (await session.execute(select(func.count(LlmUsage.id)))).scalar_one()


async def test_assessments_are_ranked_by_llm_score_and_stored(
    client: AsyncClient, db_session: AsyncSession, match_scorer: FakeMatchScorer
) -> None:
    cv_id = await setup_cv_with_offers(db_session, THREE_OFFERS, client)

    body = await assess(client, cv_id, limit=3)

    scores = [item["assessment"]["score"] for item in body["items"]]
    assert scores == [100, 50, 25]
    first = body["items"][0]["assessment"]
    assert first["strengths"] and first["rationale"] and first["model"] == "fake-scorer"
    assert first["cached"] is False
    assert body["items"][1]["assessment"]["gaps"] == [
        "CV does not mention kubernetes",
        "CV does not mention terraform",
    ]
    assert body["quota"] == {"limit": 10, "used": 3, "remaining": 7}
    assert len(match_scorer.calls) == 3

    stored = (await db_session.execute(select(MatchResult))).scalars().all()
    assert sorted(m.llm_score or 0 for m in stored) == [25, 50, 100]
    assert all(m.llm_input_hash and m.scored_at and m.llm_strengths is not None for m in stored)


async def test_repeated_request_is_served_from_cache(
    client: AsyncClient, db_session: AsyncSession, match_scorer: FakeMatchScorer
) -> None:
    cv_id = await setup_cv_with_offers(db_session, THREE_OFFERS, client)
    first = await assess(client, cv_id, limit=3)

    second = await assess(client, cv_id, limit=3)

    assert len(match_scorer.calls) == 3  # no new LLM calls
    assert all(item["assessment"]["cached"] for item in second["items"])
    assert [i["assessment"]["score"] for i in second["items"]] == [
        i["assessment"]["score"] for i in first["items"]
    ]
    assert second["quota"]["used"] == 3  # cache hits are free


async def test_changed_offer_is_reassessed_others_stay_cached(
    client: AsyncClient, db_session: AsyncSession, match_scorer: FakeMatchScorer
) -> None:
    cv_id = await setup_cv_with_offers(db_session, THREE_OFFERS, client)
    await assess(client, cv_id, limit=3)
    await db_session.execute(
        update(JobOffer).where(JobOffer.title == "offer 1").values(description="Python only.")
    )

    body = await assess(client, cv_id, limit=3)

    by_title = {i["offer"]["title"]: i["assessment"] for i in body["items"]}
    assert by_title["offer 1"]["cached"] is False
    assert by_title["offer 1"]["score"] == 100
    assert by_title["offer 0"]["cached"] and by_title["offer 2"]["cached"]
    assert len(match_scorer.calls) == 4
    assert body["quota"]["used"] == 4


async def test_cache_key_depends_on_model_and_texts() -> None:
    base = assessment_input_hash("model-a", "cv", "offer")
    assert base == assessment_input_hash("model-a", "cv", "offer")
    assert base != assessment_input_hash("model-b", "cv", "offer")
    assert base != assessment_input_hash("model-a", "cv2", "offer")
    assert base != assessment_input_hash("model-a", "cv", "offer2")


async def test_quota_exceeded_returns_429_without_calling_llm(
    client: AsyncClient,
    db_session: AsyncSession,
    match_scorer: FakeMatchScorer,
    app_settings: Settings,
) -> None:
    app_settings.llm_daily_limit_per_ip = 2
    cv_id = await setup_cv_with_offers(db_session, THREE_OFFERS, client)

    response = await client.post(f"/cvs/{cv_id}/matches/assessments", params={"limit": 3})

    assert response.status_code == 429
    assert response.json()["detail"] == {
        "message": "Daily LLM assessment limit reached",
        "limit": 2,
        "used": 0,
        "remaining": 2,
        "needed": 3,
    }
    assert match_scorer.calls == []
    assert await usage_count(db_session) == 0

    # Within the limit it still works, and then cached results stay available.
    assert (await assess(client, cv_id, limit=2))["quota"]["remaining"] == 0
    assert all(i["assessment"]["cached"] for i in (await assess(client, cv_id, limit=2))["items"])


async def test_usage_older_than_24h_does_not_count(
    client: AsyncClient, db_session: AsyncSession, app_settings: Settings
) -> None:
    app_settings.llm_daily_limit_per_ip = 1
    cv_id = await setup_cv_with_offers(db_session, THREE_OFFERS[:1], client)
    await assess(client, cv_id, limit=1)
    await db_session.execute(
        update(LlmUsage).values(created_at=LlmUsage.created_at - timedelta(hours=25))
    )
    await db_session.execute(update(MatchResult).values(llm_input_hash="stale"))

    body = await assess(client, cv_id, limit=1)

    assert body["quota"] == {"limit": 1, "used": 1, "remaining": 0}


class FlakyScorer(FakeMatchScorer):
    """Fails for offers whose text contains a marker."""

    def __init__(self, marker: str) -> None:
        super().__init__()
        self.marker = marker

    async def assess(self, cv_text: str, offer_text: str) -> AssessmentResult:
        if self.marker in offer_text:
            raise LLMError("provider overloaded", retryable=True)
        return await super().assess(cv_text, offer_text)


@pytest.mark.parametrize("match_scorer", [FlakyScorer("Kubernetes")])
async def test_partial_llm_failure_returns_other_assessments(
    client: AsyncClient, db_session: AsyncSession, match_scorer: FlakyScorer
) -> None:
    cv_id = await setup_cv_with_offers(db_session, THREE_OFFERS, client)

    body = await assess(client, cv_id, limit=3)

    failed = [i for i in body["items"] if i["assessment"] is None]
    assert [i["offer"]["title"] for i in failed] == ["offer 1"]
    assert body["items"][-1] == failed[0]  # unassessed offers go last
    assert body["quota"]["used"] == 2  # the failed call is not charged
    assert await usage_count(db_session) == 2


@pytest.mark.parametrize("match_scorer", [FlakyScorer("Python")])
async def test_total_llm_failure_returns_503(
    client: AsyncClient, db_session: AsyncSession, match_scorer: FlakyScorer
) -> None:
    cv_id = await setup_cv_with_offers(db_session, THREE_OFFERS, client)

    response = await client.post(f"/cvs/{cv_id}/matches/assessments", params={"limit": 3})

    assert response.status_code == 503
    assert await usage_count(db_session) == 0


async def test_assessments_for_unknown_cv_return_404(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await setup_cv_with_offers(db_session, [], client)
    assert (await client.post("/cvs/999999/matches/assessments")).status_code == 404


async def test_assessments_require_login(client: AsyncClient, db_session: AsyncSession) -> None:
    cv_id = await setup_cv_with_offers(db_session, THREE_OFFERS[:1])
    assert (await client.post(f"/cvs/{cv_id}/matches/assessments")).status_code == 401


async def test_assessments_for_cv_without_embedding_return_409(
    client: AsyncClient, db_session: AsyncSession, job_queue: FakeJobQueue
) -> None:
    cv = await make_user_with_cv(db_session)
    cv_id = cv.id
    login_as(client, cv.user_id)

    response = await client.post(f"/cvs/{cv_id}/matches/assessments")

    assert response.status_code == 409
    assert job_queue.jobs == [(EMBED_CVS, ([cv_id],))]


async def test_assessments_limit_is_capped(client: AsyncClient, db_session: AsyncSession) -> None:
    cv_id = await setup_cv_with_offers(db_session, THREE_OFFERS[:1], client)
    url = f"/cvs/{cv_id}/matches/assessments"
    assert (await client.post(url, params={"limit": 11})).status_code == 422
    assert (await client.post(url, params={"limit": 0})).status_code == 422


# --- quota subjects ---


def test_demo_users_are_charged_per_ip_others_per_user(app_settings: Settings) -> None:
    demo = User(id=1, email="d@example.com", full_name="D", is_demo=True)
    regular = User(id=2, email="r@example.com", full_name="R", is_demo=False)
    app_settings.llm_daily_limit_per_ip, app_settings.llm_daily_limit_per_user = 5, 50

    assert quota_subject_for(demo, "203.0.113.7", app_settings) == QuotaSubject(
        "ip:203.0.113.7", 1, 5
    )
    assert quota_subject_for(regular, "203.0.113.7", app_settings) == QuotaSubject("user:2", 2, 50)


async def test_quota_is_separate_per_ip(db_session: AsyncSession) -> None:
    cv = await make_user_with_cv(db_session)
    first = QuotaSubject("ip:198.51.100.1", cv.user_id, limit=2)
    second = QuotaSubject("ip:198.51.100.2", cv.user_id, limit=2)

    await reserve_quota(db_session, first, "m", 2)
    with pytest.raises(QuotaExceededError):
        await reserve_quota(db_session, first, "m", 1)
    await reserve_quota(db_session, second, "m", 2)  # another visitor is unaffected

    assert (await get_quota(db_session, first)).remaining == 0
    assert (await get_quota(db_session, second)).used == 2
