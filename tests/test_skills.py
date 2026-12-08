"""Technology extraction: dictionary, synonyms, text search, LLM fallback with a cache."""

import json
from typing import Any

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from jobradar import worker
from jobradar.cli import build_parser
from jobradar.config import Settings
from jobradar.llm.base import LLMError
from jobradar.llm.gemini_json import GeminiJsonClient
from jobradar.models import TechAlias
from jobradar.repositories.offers import update_offer
from jobradar.skills.dictionary import find_in_text, is_not_technology, normalize_tag
from jobradar.skills.extraction import (
    CvSkills,
    cv_skills,
    extract_offer_skills,
    reset_offer_skills,
    resolve_unknown,
    unknown_tags,
)
from jobradar.skills.normalizer import FakeTagNormalizer, GeminiTagNormalizer, NormalizedTags
from tests.factories import make_company, make_offer


@pytest.mark.parametrize(
    ("tag", "canonical"),
    [
        ("Postgres", "PostgreSQL"),
        ("postgresql", "PostgreSQL"),
        ("K8s", "Kubernetes"),
        ("ReactJS", "React"),
        ("golang", "Go"),
        ("Go", "Go"),
        ("Python 3.12", "Python"),
        ("Angular (16+)", "Angular"),
        ("spring_boot", "Spring Boot"),
        ("ASP.NET Core", ".NET"),
        ("C#", "C#"),
        ("GitHub Actions", "CI/CD"),
        ("Underwater basket weaving", None),
    ],
)
def test_normalize_tag(tag: str, canonical: str | None) -> None:
    assert normalize_tag(tag) == canonical


def test_not_technologies() -> None:
    assert is_not_technology("English") and is_not_technology("B2B")
    assert not is_not_technology("Python")


def test_find_in_text() -> None:
    text = (
        "Senior engineer: Python3, PostgreSQL, Spring Boot and C++/C#; some .NET and Node.js. "
        "A go-to person for R&D, also React Native. CI/CD with GitHub Actions."
    )
    assert find_in_text(text) == {
        "Python", "PostgreSQL", "Spring Boot", "C++", "C#", ".NET", "Node.js",
        "React Native", "CI/CD",
    }  # fmt: skip
    # ambiguous words are never read from free text: "Go" in "go-to", "R" in "R&D", "C" alone
    assert not find_in_text("We go to the C-level R&D meeting") & {"Go", "R", "C"}
    # Polish "jest" ("is") is not the Jest framework; as an offer tag it still is
    assert find_in_text("Zespół jest zdalny, uczenie maszynowe") == {"AI/ML"}
    assert normalize_tag("Jest") == "Jest"
    assert cv_skills("Doświadczenie: FastAPI, Docker, k8s") == {"FastAPI", "Docker", "Kubernetes"}


def test_unknown_tags_skip_known_and_non_technologies() -> None:
    assert unknown_tags(["Python", "English", " Quarkus ", "", "B2B", "Micronaut 4"]) == {
        "quarkus",
        "micronaut 4",
    }


class CountingNormalizer(FakeTagNormalizer):
    def __init__(self, fail: bool = False) -> None:
        self.calls: list[list[str]] = []
        self.fail = fail

    async def normalize(self, tags: list[str]) -> NormalizedTags:
        self.calls.append(tags)
        if self.fail:
            raise LLMError("quota", retryable=True)
        answers = {"quarkus": "Quarkus", "postgres db": "postgres", "teamwork skills": None}
        return NormalizedTags({t: answers.get(t, t.title()) for t in tags}, 100, 20)


async def test_unknown_tags_go_to_the_llm_once_then_come_from_the_cache(
    db_session: AsyncSession, app_settings: Settings
) -> None:
    normalizer = CountingNormalizer()
    keys = {"quarkus", "postgres db", "teamwork skills"}

    first = await resolve_unknown(db_session, keys, normalizer, app_settings, max_llm_tags=10)
    second = await resolve_unknown(db_session, keys, normalizer, app_settings, max_llm_tags=10)

    # the LLM's "postgres" is re-normalised by the dictionary; None = not a technology
    assert first == second == {
        "quarkus": "Quarkus", "postgres db": "PostgreSQL", "teamwork skills": None,
    }  # fmt: skip
    assert len(normalizer.calls) == 1
    cached = await db_session.scalars(select(TechAlias.raw).order_by(TechAlias.raw))
    assert list(cached) == ["postgres db", "quarkus", "teamwork skills"]


async def test_llm_budget_batches_and_errors(
    db_session: AsyncSession, app_settings: Settings
) -> None:
    keys = {f"tool{i:03d}" for i in range(120)}
    normalizer = CountingNormalizer()
    resolved = await resolve_unknown(db_session, keys, normalizer, app_settings, max_llm_tags=60)
    assert [len(c) for c in normalizer.calls] == [50, 10] and len(resolved) == 60

    failing = CountingNormalizer(fail=True)
    assert await resolve_unknown(db_session, {"brand new"}, failing, app_settings, 10) == {}
    assert await db_session.get(TechAlias, "brand new") is None  # retried next time


async def test_extract_offer_skills(db_session: AsyncSession, app_settings: Settings) -> None:
    company = await make_company(db_session)
    offer = await make_offer(
        db_session, company, title="Python Developer",
        description="We use FastAPI and Postgres. English required.",
    )  # fmt: skip
    offer.technologies = ["python", "Quarkus", "English", "teamwork skills", "Docker Compose"]
    await db_session.flush()
    normalizer = CountingNormalizer()

    assert await extract_offer_skills(db_session, normalizer, app_settings) >= 1
    assert offer.skills == ["Docker", "FastAPI", "PostgreSQL", "Python", "Quarkus"]
    assert await extract_offer_skills(db_session, normalizer, app_settings) == 0  # all done

    await update_offer(db_session, offer, {"technologies": ["Rust"]})
    assert offer.skills is None  # changed offers are extracted again (SQL NULL, not JSON null)
    assert await extract_offer_skills(db_session, normalizer, app_settings) == 1
    assert offer.skills == ["FastAPI", "PostgreSQL", "Python", "Rust"]

    assert await reset_offer_skills(db_session) >= 1
    assert await extract_offer_skills(db_session, normalizer, app_settings) >= 1


async def test_gemini_normalizer_parses_the_structured_answer() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert body["generationConfig"]["responseMimeType"] == "application/json"
        answer = {"items": [{"raw": "quarkus", "canonical": "Quarkus"},
                            {"raw": "teamwork", "canonical": None}]}  # fmt: skip
        payload: dict[str, Any] = {
            "candidates": [{"content": {"parts": [{"text": json.dumps(answer)}]},
                            "finishReason": "STOP"}],
            "usageMetadata": {"promptTokenCount": 120, "candidatesTokenCount": 30},
        }  # fmt: skip
        return httpx.Response(200, json=payload)

    client = httpx.AsyncClient(
        base_url="https://gemini.test", transport=httpx.MockTransport(handler)
    )
    normalizer = GeminiTagNormalizer(GeminiJsonClient("key", model="m", client=client))
    result = await normalizer.normalize(["quarkus", "teamwork", "missing"])
    assert result.mapping == {"quarkus": "Quarkus", "teamwork": None, "missing": None}
    assert (result.input_tokens, result.output_tokens) == (120, 30)
    await normalizer.aclose()


def test_worker_and_cli() -> None:
    job = next(j for j in worker.WorkerSettings.cron_jobs if j.name == "cron:extract_skills")
    assert job.minute == {25} and job.run_at_startup
    assert build_parser().parse_args(["skills", "--reset"]).reset


def test_cv_skills_fall_back_to_whole_words_for_tags_outside_the_dictionary() -> None:
    cv = CvSkills("Projektowałam API w FastAPI, code review w Gerrit; k8s, C#.")
    assert cv.has("Kubernetes") and cv.has("FastAPI")  # dictionary with synonyms
    assert cv.has("API") and cv.has("gerrit")  # unknown tags: literal whole word
    assert not cv.has("Terraform")  # a dictionary technology is never guessed from text
    assert not cv.has("Fast")  # only whole words ("FastAPI" is not "Fast")
    assert not cv.has("Bazel")
