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
from jobradar.models import JobOffer, LlmUsage, MatchResult
from jobradar.queue import EMBED_CVS
from jobradar.services.assessment import assessment_input_hash
from tests.conftest import FakeJobQueue
from tests.factories import make_company, make_offer, make_user_with_cv

CV_SKILLS = "Python, FastAPI, PostgreSQL"  # content of the factory CV


async def setup_cv_with_offers(session: AsyncSession, descriptions: Sequence[str]) -> int:
    cv_id = (await make_user_with_cv(session)).id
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
    cv_id = await setup_cv_with_offers(db_session, THREE_OFFERS)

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
    cv_id = await setup_cv_with_offers(db_session, THREE_OFFERS)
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
    cv_id = await setup_cv_with_offers(db_session, THREE_OFFERS)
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
    app_settings.llm_daily_limit_per_user = 2
    cv_id = await setup_cv_with_offers(db_session, THREE_OFFERS)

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
    app_settings.llm_daily_limit_per_user = 1
    cv_id = await setup_cv_with_offers(db_session, THREE_OFFERS[:1])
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
    cv_id = await setup_cv_with_offers(db_session, THREE_OFFERS)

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
    cv_id = await setup_cv_with_offers(db_session, THREE_OFFERS)

    response = await client.post(f"/cvs/{cv_id}/matches/assessments", params={"limit": 3})

    assert response.status_code == 503
    assert await usage_count(db_session) == 0


async def test_assessments_for_unknown_cv_return_404(client: AsyncClient) -> None:
    assert (await client.post("/cvs/999999/matches/assessments")).status_code == 404


async def test_assessments_for_cv_without_embedding_return_409(
    client: AsyncClient, db_session: AsyncSession, job_queue: FakeJobQueue
) -> None:
    cv_id = (await make_user_with_cv(db_session)).id

    response = await client.post(f"/cvs/{cv_id}/matches/assessments")

    assert response.status_code == 409
    assert job_queue.jobs == [(EMBED_CVS, ([cv_id],))]


async def test_assessments_limit_is_capped(client: AsyncClient, db_session: AsyncSession) -> None:
    cv_id = await setup_cv_with_offers(db_session, THREE_OFFERS[:1])
    url = f"/cvs/{cv_id}/matches/assessments"
    assert (await client.post(url, params={"limit": 11})).status_code == 422
    assert (await client.post(url, params={"limit": 0})).status_code == 422
