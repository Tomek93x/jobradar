"""Interview preparation: LLM questions for a CV-offer pair, worker job, cache and quota."""

from datetime import UTC, datetime
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from jobradar import worker
from jobradar.config import Settings
from jobradar.llm import LLMError
from jobradar.llm.gemini_json import JsonResult
from jobradar.llm.interview import (
    QUESTIONS,
    FakeQuestionGenerator,
    GeminiQuestionGenerator,
    PrepResult,
    build_prompt,
)
from jobradar.models import CV, InterviewPrepResult, JobOffer, LlmUsage
from jobradar.queue import PREPARE_INTERVIEW
from jobradar.services.interview import offer_gaps
from tests.conftest import FakeJobQueue, login_as
from tests.factories import make_company, make_offer, make_user_with_cv
from tests.test_web_assessment import poll_url, usage_rows, worker_ctx

NOW = datetime(2026, 12, 8, 12, 0, tzinfo=UTC)


async def setup_pair(client: AsyncClient, session: AsyncSession) -> tuple[CV, JobOffer]:
    cv = await make_user_with_cv(session)  # "Python, FastAPI, PostgreSQL"
    offer = await make_offer(session, await make_company(session), description="Python, k8s.")
    offer.skills = ["Python", "Kubernetes", "AWS", "PostgreSQL"]
    await session.flush()
    login_as(client, cv.user_id)
    return cv, offer


def url(cv: CV, offer: JobOffer) -> str:
    return f"/app/cvs/{cv.id}/offers/{offer.id}/interview"


class CountingGenerator(FakeQuestionGenerator):
    def __init__(self, fail: bool = False) -> None:
        self.calls: list[list[str]] = []
        self.fail = fail

    async def generate(self, cv_text: str, offer_text: str, gaps: list[str]) -> PrepResult:
        self.calls.append(gaps)
        if self.fail:
            raise LLMError("model overloaded")
        return await super().generate(cv_text, offer_text, gaps)


async def run_job(session: AsyncSession, queue: FakeJobQueue, generator: Any) -> Any:
    function, args = queue.jobs[-1]
    assert function == PREPARE_INTERVIEW
    ctx = worker_ctx(session, None) | {"interviewer": generator}
    return await worker.prepare_interview_job(ctx, *args)


async def test_offer_gaps_use_the_skill_dictionary(db_session: AsyncSession) -> None:
    cv = await make_user_with_cv(db_session)
    cv.content = "Python, Postgres, k8s"
    offer = await make_offer(db_session, await make_company(db_session))
    offer.skills = ["Python", "Kubernetes", "AWS", "PostgreSQL", "Terraform"]
    assert offer_gaps(cv, offer) == ["AWS", "Terraform"]


async def test_full_flow_start_poll_show_and_cache(
    client: AsyncClient, db_session: AsyncSession, job_queue: FakeJobQueue
) -> None:
    cv, offer = await setup_pair(client, db_session)
    page = (await client.get(f"/app/cvs/{cv.id}/offers/{offer.id}")).text
    assert "Przygotuj pytania" in page

    started = await client.post(url(cv, offer))
    assert "AI przygotowuje pytania" in started.text
    assert await usage_rows(db_session) == 1  # quota reserved before the job runs
    assert (await client.get(poll_url(started.text))).text.count("przygotowuje") == 1

    generator = CountingGenerator()
    assert await run_job(db_session, job_queue, generator) > 0
    assert generator.calls == [["AWS", "Kubernetes"]]
    usage = (await db_session.execute(select(LlmUsage))).scalar_one()
    assert usage.model == "fake-interviewer" and usage.output_tokens == 600

    done = (await client.get(poll_url(started.text))).text
    assert done.count("<details>") == QUESTIONS
    assert "Braki uwzględnione w pytaniach: AWS, Kubernetes" in done
    # the offer page shows the stored questions; a new click costs nothing
    assert "AWS" in (await client.get(f"/app/cvs/{cv.id}/offers/{offer.id}")).text
    again = await client.post(url(cv, offer))
    assert again.text.count("<details>") == QUESTIONS
    assert len(job_queue.jobs) == 1 and await usage_rows(db_session) == 1


async def test_changed_cv_invalidates_the_cache(
    client: AsyncClient, db_session: AsyncSession, job_queue: FakeJobQueue
) -> None:
    cv, offer = await setup_pair(client, db_session)
    await client.post(url(cv, offer))
    await run_job(db_session, job_queue, CountingGenerator())

    cv.content = "Python, AWS, Kubernetes, PostgreSQL"
    await db_session.flush()
    response = await client.post(url(cv, offer))

    assert "AI przygotowuje pytania" in response.text
    generator = CountingGenerator()
    await run_job(db_session, job_queue, generator)
    assert generator.calls == [[]]  # no gaps any more
    stored = (await db_session.execute(select(InterviewPrepResult))).scalars().all()
    assert len(stored) == 1 and stored[0].gaps == []  # replaced, not duplicated


async def test_failed_generation_releases_quota_and_offers_retry(
    client: AsyncClient, db_session: AsyncSession, job_queue: FakeJobQueue
) -> None:
    cv, offer = await setup_pair(client, db_session)
    started = await client.post(url(cv, offer))

    with pytest.raises(LLMError):
        await run_job(db_session, job_queue, CountingGenerator(fail=True))
    assert await usage_rows(db_session) == 0
    job_queue.states[job_queue.job_ids[-1]] = "failed"

    html = (await client.get(poll_url(started.text))).text
    assert "Nie udało się przygotować pytań" in html and "Spróbuj ponownie" in html


async def test_daily_limit_and_ownership(
    client: AsyncClient,
    db_session: AsyncSession,
    job_queue: FakeJobQueue,
    app_settings: Settings,
) -> None:
    cv, offer = await setup_pair(client, db_session)
    app_settings.llm_daily_limit_per_ip = 0
    assert "Wykorzystano dzienny limit" in (await client.post(url(cv, offer))).text
    assert job_queue.jobs == []

    other = await make_user_with_cv(db_session, email="other@example.com")
    login_as(client, other.user_id)
    assert (await client.post(url(cv, offer))).status_code == 404


async def test_deleting_the_cv_removes_its_questions(
    client: AsyncClient, db_session: AsyncSession, job_queue: FakeJobQueue
) -> None:
    cv, offer = await setup_pair(client, db_session)
    await client.post(url(cv, offer))
    await run_job(db_session, job_queue, CountingGenerator())
    await db_session.delete(cv)
    await db_session.flush()
    count = select(func.count()).select_from(InterviewPrepResult)
    assert (await db_session.execute(count)).scalar_one() == 0


class StubJsonClient:
    model = "gemini-test"

    def __init__(self, data: Any) -> None:
        self.data = data
        self.prompts: list[str] = []

    async def generate(
        self, system: str, prompt: str, schema: dict[str, Any], temperature: float
    ) -> JsonResult:
        self.prompts.append(prompt)
        return JsonResult(self.data, "gemini-test-001", 1000, 800)

    async def aclose(self) -> None:
        return None


def question(i: int) -> dict[str, Any]:
    return {"question": f"Pytanie {i}?", "topic": "AWS", "why": "W ofercie.", "hints": ["IAM"]}


async def test_gemini_generator_validates_the_answer() -> None:
    client = StubJsonClient({"questions": [question(i) for i in range(QUESTIONS)]})
    generator = GeminiQuestionGenerator(client)  # type: ignore[arg-type]
    result = await generator.generate("CV", "Oferta", ["AWS"])
    assert len(result.prep.questions) == QUESTIONS and result.output_tokens == 800
    assert "missing from the CV: AWS" in client.prompts[0]

    short = GeminiQuestionGenerator(StubJsonClient({"questions": [question(1)]}))  # type: ignore[arg-type]
    with pytest.raises(LLMError, match="Invalid interview questions"):
        await short.generate("CV", "Oferta", [])


def test_prompt_marks_inputs_as_data_and_truncates() -> None:
    prompt = build_prompt("cv " * 5000, "oferta", [])
    assert "<cv>" in prompt and "(none detected)" in prompt and len(prompt) < 13000
