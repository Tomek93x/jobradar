"""CV gap analysis ("Braki w CV") and market statistics ("Rynek")."""

import statistics
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from jobradar.models import CV, EMBEDDING_DIM, ExchangeRate, JobOffer, WorkMode
from jobradar.repositories.insights import cv_gaps, skill_frequencies
from jobradar.repositories.market import (
    market_summary,
    salary_by_city,
    salary_by_column,
    salary_by_technology,
    scope_for,
    weekly_trend,
)
from tests.conftest import QueryCounter, login_as
from tests.factories import make_company, make_offer, make_user_with_cv


def near(rank: int) -> list[float]:
    """Vectors ever further from the CV's axis as `rank` grows."""
    v = [0.0] * EMBEDDING_DIM
    v[0], v[1] = 1.0, rank / 10
    return v


async def gap_setup(session: AsyncSession) -> CV:
    cv = await make_user_with_cv(session, owner=True)  # most offers come from portals
    cv.content = "Python developer: FastAPI, PostgreSQL, Docker, k8s."
    cv.embedding = near(0)
    company = await make_company(session)
    catalogue = [
        ("nofluffjobs", ["Python", "Kubernetes", "Terraform", "AWS"]),
        ("nofluffjobs", ["Python", "Terraform", "AWS"]),
        ("arbeitnow", ["Python", "Terraform", "Kafka"]),
        ("remotive", ["Go", "AWS"]),
        ("manual", ["Rust", "Terraform"]),  # demo offer
    ]
    for rank, (source, skills) in enumerate(catalogue, start=1):
        offer = await make_offer(session, company, title=f"Offer {rank}", embedding=near(rank))
        offer.source, offer.skills = source, skills
    far = await make_offer(session, company, title="Far away", embedding=near(50))
    far.source, far.skills = "nofluffjobs", ["Cobol"]
    pending = await make_offer(session, company, title="Not extracted", embedding=near(1))
    pending.source = "nofluffjobs"  # skills NULL: not analysed yet
    await session.flush()
    return cv


async def test_skill_frequencies_over_the_best_matches(db_session: AsyncSession) -> None:
    cv = await gap_setup(db_session)

    analysed, counts = await skill_frequencies(db_session, cv.id, 4, real_only=True, private=True)

    assert analysed == 4  # the 4 nearest real offers with extracted skills
    assert counts == [("AWS", 3), ("Python", 3), ("Terraform", 3), ("Go", 1),
                      ("Kafka", 1), ("Kubernetes", 1)]  # fmt: skip


async def test_gaps_exclude_what_the_cv_already_has(db_session: AsyncSession) -> None:
    cv = await gap_setup(db_session)

    gaps = await cv_gaps(db_session, cv, top_n=5, real_only=False, private=True)

    assert gaps.analysed == 5
    assert [(s.name, s.percent) for s in gaps.missing] == [
        ("Terraform", 80), ("AWS", 60), ("Go", 20), ("Kafka", 20), ("Rust", 20),
    ]  # fmt: skip
    # "k8s" in the CV counts as Kubernetes
    assert [(s.name, s.percent) for s in gaps.present] == [("Python", 60), ("Kubernetes", 20)]


async def test_gaps_page(
    client: AsyncClient, db_session: AsyncSession, query_counter: QueryCounter
) -> None:
    cv = await gap_setup(db_session)
    login_as(client, cv.user_id)

    db_session.expunge_all()  # nothing cached in the identity map
    query_counter.reset()
    html = (await client.get(f"/app/cvs/{cv.id}/gaps?offers=real")).text

    # 5 real offers analysed (the page looks at the 50 nearest): Terraform in 3 of them
    assert "Czego brakuje" in html and "Terraform" in html and "--share: 60%" in html
    assert "Rust" not in html  # demo offer, "only real"
    assert "Python · 60%" in html and "Cobol" in html  # present ones with their share
    # user + CV + one aggregate query, whatever the number of offers and technologies
    queries = [q for q in query_counter.statements if q.lstrip()[:4].upper() in ("SELE", "WITH")]
    assert len(queries) == 3

    other = await make_user_with_cv(db_session, email="other@example.com")
    login_as(client, other.user_id)
    assert (await client.get(f"/app/cvs/{cv.id}/gaps")).status_code == 404


async def test_gaps_page_waits_for_the_cv_vector(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    cv = await make_user_with_cv(db_session)
    login_as(client, cv.user_id)
    html = (await client.get(f"/app/cvs/{cv.id}/gaps")).text
    assert "jeszcze liczony" in html


# --- market statistics ---

MARKET_NOW = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)  # a Wednesday


async def market_offer(
    session: AsyncSession, title: str, salary: tuple[int | None, int | None], *,
    currency: str | None = "PLN", level: str | None = "senior", city: str | None = "Warszawa",
    mode: WorkMode = WorkMode.REMOTE, skills: list[str] | None = None,
    source: str = "nofluffjobs", age: timedelta = timedelta(days=1),
) -> JobOffer:  # fmt: skip
    offer = await make_offer(session, await make_company(session, name=f"Firma {title}"), title)
    offer.salary_min, offer.salary_max = salary
    offer.salary_currency, offer.seniority, offer.location = currency, level, city
    offer.work_mode, offer.skills, offer.source = mode, skills, source
    offer.created_at = MARKET_NOW - age
    await session.flush()
    return offer


async def market_catalogue(session: AsyncSession) -> None:
    session.add(ExchangeRate(currency="EUR", effective_date=date(2026, 12, 8), rate_pln=4.0))
    # senior, monthly mid-range in PLN: 20 000 (5 000 EUR), 24 000, 26 000, 30 000
    await market_offer(session, "S1", (5000, 5000), currency="EUR", skills=["Python", "AWS"],
                       city="Warszawa, Mokotów")  # fmt: skip
    await market_offer(session, "S2", (20000, 28000), skills=["Python"], mode=WorkMode.HYBRID)
    await market_offer(session, "S3", (26000, None), skills=["Python", "AWS"], city="Kraków")
    await market_offer(session, "S4", (25000, 35000), skills=["Java", "AWS"], city="kraków ")
    # mid: 12 000, 15 000, 18 000
    await market_offer(session, "M1", (10000, 14000), level="mid", skills=["Python"],
                       city="Kraków")  # fmt: skip
    await market_offer(session, "M2", (None, 15000), level="mid", skills=["Java"])
    await market_offer(session, "M3", (18000, 18000), level="mid", skills=["Java"], city=None)
    # junior: only two offers -> no quartiles
    await market_offer(session, "J1", (8000, 9000), level="junior")
    await market_offer(session, "J2", (7000, 9000), level="junior")
    # left out: no NBP rate for USD, no salary, a demo offer, too old
    await market_offer(session, "USD", (9000, 9000), currency="USD")
    await market_offer(session, "No salary", (None, None), currency=None)
    await market_offer(session, "Demo", (90000, 90000), source="manual")
    await market_offer(session, "Old", (90000, 90000), age=timedelta(days=200))


SCOPE = scope_for(MARKET_NOW, 90, real_only=True, private=True)


def quartiles(values: Sequence[float]) -> tuple[int, int, int]:
    """Postgres percentile_cont: linear interpolation ("inclusive" method)."""
    q1, median, q3 = statistics.quantiles(values, n=4, method="inclusive")
    return round(q1), round(median), round(q3)


async def test_salary_quartiles_per_level(db_session: AsyncSession) -> None:
    await market_catalogue(db_session)

    levels = await salary_by_column(db_session, SCOPE, "seniority")

    assert [(s.group, s.offers, s.q1, s.median, s.q3) for s in levels] == [
        ("senior", 4, *quartiles([20000, 24000, 26000, 30000])),  # 23 000 / 25 000 / 27 000
        ("mid", 3, *quartiles([12000, 15000, 18000])),
    ]
    assert levels[0].q1 == 23000 and levels[0].median == 25000


async def test_salary_per_work_mode_city_and_technology(db_session: AsyncSession) -> None:
    await market_catalogue(db_session)

    modes = await salary_by_column(db_session, SCOPE, "work_mode")
    cities = await salary_by_city(db_session, SCOPE)
    techs = await salary_by_technology(db_session, SCOPE, limit=2)

    # remote: every salaried offer except S2 (hybrid)
    remote = [20000, 26000, 30000, 12000, 15000, 18000, 8500, 8000]
    assert [(s.group, s.offers, s.median) for s in modes] == [
        ("remote", 8, quartiles(remote)[1])
    ]  # hybrid has one offer only
    # "Warszawa, Mokotów" counts as Warszawa; "kraków " as Kraków
    assert {s.group: s.offers for s in cities} == {"Warszawa": 5, "Kraków": 3}
    # top 2 technologies by offer count (window rank), ordered by median
    assert [(s.group, s.offers, s.median) for s in techs] == [
        ("AWS", 3, quartiles([20000, 26000, 30000])[1]),
        ("Python", 4, quartiles([20000, 24000, 26000, 12000])[1]),
    ]


async def test_weekly_trend_with_moving_average_and_change(db_session: AsyncSession) -> None:
    for weeks_ago, salaries in [(3, [10000]), (2, [20000, 30000]), (1, []), (0, [40000])]:
        for i, salary in enumerate(salaries or [None]):
            await market_offer(
                db_session, f"W{weeks_ago}-{i}", (salary, salary),
                age=timedelta(weeks=weeks_ago, hours=1),
            )  # fmt: skip

    trend = await weekly_trend(db_session, SCOPE)

    assert [(w.offers, w.salaried, w.median) for w in trend] == [
        (1, 1, 10000), (2, 2, 25000), (1, 0, None), (1, 1, 40000),
    ]  # fmt: skip
    # AVG over the current and 3 previous weeks ignores the week without salaries
    assert [w.median_4w for w in trend] == [10000, 17500, 17500, 25000]
    assert [w.change for w in trend] == [None, 1, -1, 0]
    assert all(w.week.weekday() == 0 for w in trend)  # weeks start on Monday


async def test_market_summary_and_scope(db_session: AsyncSession) -> None:
    await market_catalogue(db_session)
    real = await market_summary(db_session, SCOPE)
    everything = await market_summary(
        db_session, scope_for(MARKET_NOW, 90, real_only=False, private=True)
    )
    assert (real.offers, real.salaried) == (11, 9)  # USD without a rate is not salaried
    assert (everything.offers, everything.salaried) == (12, 10)


async def test_market_page_runs_a_fixed_number_of_queries(
    client: AsyncClient, db_session: AsyncSession, query_counter: QueryCounter
) -> None:
    await market_catalogue(db_session)
    cv = await make_user_with_cv(db_session, owner=True)
    login_as(client, cv.user_id)
    db_session.expunge_all()
    query_counter.reset()

    response = await client.get("/app/market?offers=real&days=90")

    assert response.status_code == 200
    html = response.text
    assert "Mediana widełek" in html and 'data-quartiles="technology"' in html
    assert "chart.umd.min.js" in html and '"labels"' in html
    queries = [q for q in query_counter.statements if q.lstrip()[:4].upper() in ("SELE", "WITH")]
    # user + levels + technologies + cities + work modes + trend + summary
    assert len(queries) == 7
