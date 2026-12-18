"""Hybrid offer search: Postgres full text (tsvector + GIN) + vectors, fused with RRF."""

from collections.abc import Sequence
from datetime import UTC, datetime

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from jobradar.embeddings import FakeEmbeddingProvider
from jobradar.models import EMBEDDING_DIM, JobOffer
from jobradar.repositories.offer_browse import OfferFilters, search_offers
from jobradar.repositories.search import (
    RRF_K,
    SearchMode,
    any_terms_query,
    hybrid_search,
    query_terms,
    text_query,
)
from jobradar.services.query_embedding import QueryEmbedder
from tests.conftest import login_as
from tests.factories import make_company, make_offer, make_user_with_cv

NOW = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)
ACTIVE = select(JobOffer).where(JobOffer.expired_at.is_(None))


def axis(i: int, j: int | None = None, w: float = 0.0) -> list[float]:
    v = [0.0] * EMBEDDING_DIM
    v[i] = 1.0
    if j is not None:
        v[j] = w
    return v


async def offer(
    session: AsyncSession,
    title: str,
    description: str = "Opis stanowiska.",
    technologies: Sequence[str] = (),
    embedding: list[float] | None = None,
) -> JobOffer:
    company = await make_company(session, name=f"Firma {title}")
    created = await make_offer(session, company, title, embedding, description)
    created.technologies = list(technologies)
    await session.flush()
    return created


async def found(session: AsyncSession, query: str) -> list[str]:
    hits = await hybrid_search(session, ACTIVE, tsquery=text_query(query), vector=None)
    titles = {o.id: o.title for o in (await session.execute(select(JobOffer))).scalars()}
    return [titles[h.offer_id] for h in hits]


def test_query_terms_strip_operators() -> None:
    assert query_terms("Backend & (Python) | !k8s:* C#") == ["backend", "python", "k8s", "c"]
    assert query_terms("  ") == []
    assert len(query_terms(" ".join(f"w{i}" for i in range(20)))) == 8


async def test_full_text_handles_polish_inflection_accents_and_english_stems(
    db_session: AsyncSession,
) -> None:
    await offer(db_session, "Starszy programista Java", "Praca nad źródłami danych.")
    await offer(db_session, "Senior Python Developer", "We build data pipelines.")
    await offer(db_session, "Księgowa", "Faktury i rozliczenia.")

    assert await found(db_session, "programisty") == ["Starszy programista Java"]  # inflection
    assert await found(db_session, "zrodla") == ["Starszy programista Java"]  # no accents
    assert await found(db_session, "developers") == ["Senior Python Developer"]  # English stem
    assert await found(db_session, "python pipeline") == ["Senior Python Developer"]  # AND
    assert await found(db_session, "python faktury") == []
    assert await found(db_session, "!!!") == []


async def test_title_and_tags_outrank_the_description(db_session: AsyncSession) -> None:
    await offer(db_session, "Backend Developer", "Kafka experience is a plus.")
    await offer(db_session, "Data Engineer", "Streams.", technologies=["Kafka"])
    await offer(db_session, "Kafka Platform Engineer", "Streams.")

    assert await found(db_session, "kafka") == [
        "Kafka Platform Engineer",  # title (A)
        "Data Engineer",  # tag (B)
        "Backend Developer",  # description (C)
    ]


async def test_rrf_fuses_both_rankings(db_session: AsyncSession) -> None:
    # text side: only the two "Rust" offers; vector side: nearest to axis 0 first
    both = await offer(db_session, "Rust Developer", embedding=axis(0, 1, 0.5))
    text_only = await offer(db_session, "Rust Engineer", embedding=axis(5))
    vector_only = await offer(db_session, "Systems Programmer", embedding=axis(0))

    hits = await hybrid_search(db_session, ACTIVE, tsquery=text_query("rust"), vector=axis(0))

    by_id = {h.offer_id: h for h in hits}
    assert hits[0].offer_id == both.id  # on both lists
    assert by_id[both.id].text_rank is not None and by_id[both.id].vector_rank == 2
    assert by_id[vector_only.id].text_rank is None and by_id[vector_only.id].vector_rank == 1
    assert by_id[text_only.id].vector_rank == 3
    hit = by_id[both.id]
    expected = 1 / (RRF_K + hit.text_rank) + 1 / (RRF_K + hit.vector_rank)  # type: ignore[operator]
    assert hit.score == pytest.approx(expected)
    assert hits == sorted(hits, key=lambda h: (-h.score, h.offer_id))

    text = await hybrid_search(
        db_session, ACTIVE, tsquery=text_query("rust"), vector=axis(0), mode=SearchMode.TEXT
    )
    vector = await hybrid_search(
        db_session, ACTIVE, tsquery=text_query("rust"), vector=axis(0), mode=SearchMode.VECTOR
    )
    assert {h.offer_id for h in text} == {both.id, text_only.id}
    assert [h.offer_id for h in vector] == [vector_only.id, both.id, text_only.id]


async def test_any_terms_query_matches_one_of_the_technologies(db_session: AsyncSession) -> None:
    await offer(db_session, "Go Developer", technologies=["Go"])
    await offer(db_session, "Java Developer", technologies=["Java", "Spring"])
    hits = await hybrid_search(
        db_session, ACTIVE, tsquery=any_terms_query(["Spring", "Terraform"]), vector=None
    )
    assert len(hits) == 1


async def test_search_respects_the_filters_and_pages(db_session: AsyncSession) -> None:
    for i in range(3):
        await offer(db_session, f"Python Developer {i}")
    expired = await offer(db_session, "Python Developer old")
    expired.expired_at = NOW
    demo = await offer(db_session, "Python Developer demo")
    demo.source = "manual"
    for o in (await db_session.execute(select(JobOffer))).scalars():
        if o.source == "manual" and o is not demo:
            o.source = "nofluffjobs"
    await db_session.flush()

    page, total = await search_offers(
        db_session,
        OfferFilters(source="real"),
        NOW,
        text="python",
        vector=None,
        limit=2,
        private=True,
    )

    assert total == 3 and len(page) == 2  # no expired, no demo offer
    assert all(hit.text_rank for _, hit in page)


async def test_query_embedder_caches_and_survives_failures() -> None:
    provider = FakeEmbeddingProvider()
    embedder = QueryEmbedder(provider, max_entries=1)
    first = await embedder.embed("Python  Backend")
    assert await embedder.embed("python backend") == first
    assert len(provider.calls) == 1
    await embedder.embed("java")  # evicts the oldest entry
    await embedder.embed("python backend")
    assert len(provider.calls) == 3
    assert await embedder.embed("   ") is None

    class Broken(FakeEmbeddingProvider):
        async def embed(self, texts: Sequence[str]) -> list[list[float]]:
            raise RuntimeError("API down")

    assert await QueryEmbedder(Broken()).embed("python") is None


async def test_search_box_on_the_offers_page(client: AsyncClient, db_session: AsyncSession) -> None:
    cv = await make_user_with_cv(db_session)
    login_as(client, cv.user_id)
    provider = FakeEmbeddingProvider()
    titles = ["Programista Python", "Java Developer", "Księgowa"]
    vectors = await provider.embed(titles)
    for title, vector in zip(titles, vectors, strict=True):
        await offer(db_session, title, embedding=vector)

    html = (await client.get("/app/offers?source=&q=programisty+python")).text

    assert 'value="programisty python"' in html and "najtrafniejszych wyników" in html
    assert html.index("Programista Python") < html.index("Java Developer")
    assert "słowa #1" in html and "znaczenie #" in html
    assert (await client.get("/app/offers?q=" + "x" * 201)).status_code == 422
