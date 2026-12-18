"""The "Wszystkie oferty" page: filters, newest first, links to the originals."""

from datetime import UTC, datetime, timedelta

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from jobradar.config import Settings
from jobradar.models import JobOffer, OfferLink, WorkMode
from jobradar.repositories.offer_browse import (
    REAL_SOURCES,
    OfferFilters,
    browse_offers,
    filter_options,
)
from tests.conftest import login_as
from tests.factories import make_company, make_offer, make_user_with_cv

NOW = datetime.now(UTC)
SECRET = "Pełny opis z portalu, który nie może wyciec."


async def offer(
    session: AsyncSession,
    title: str,
    *,
    source: str = "nofluffjobs",
    tech: tuple[str, ...] = (),
    level: str | None = None,
    mode: WorkMode = WorkMode.REMOTE,
    salary: tuple[int | None, int | None] = (None, None),
    age: timedelta = timedelta(0),
    expired: bool = False,
) -> JobOffer:
    o = await make_offer(session, await make_company(session, name=f"Firma {title}"), title=title)
    o.source, o.technologies, o.seniority, o.work_mode = source, list(tech), level, mode
    o.salary_min, o.salary_max = salary
    o.salary_currency = "PLN" if any(salary) else None
    o.created_at = NOW - age
    o.description = SECRET
    o.expired_at = NOW if expired else None
    if source not in ("manual", "seed"):
        slug = title.lower().replace(" ", "-")
        session.add(OfferLink(offer=o, source=source, url=f"https://{source}.example/{slug}"))
    await session.flush()
    return o


async def catalogue(session: AsyncSession) -> None:
    await offer(
        session,
        "Python Senior",
        tech=("Python", "FastAPI"),
        level="senior",
        salary=(20000, 28000),
        age=timedelta(hours=2),
    )
    await offer(
        session,
        "Java Mid",
        source="arbeitnow",
        tech=("Java",),
        level="mid",
        mode=WorkMode.HYBRID,
        salary=(12000, 16000),
        age=timedelta(days=5),
    )
    await offer(
        session,
        "Go Hourly",
        source="remotive",
        tech=("Go", "python-dateutil"),
        level="senior",
        mode=WorkMode.ONSITE,
        salary=(25000, None),
        age=timedelta(days=40),
    )
    await offer(session, "Demo Python", source="manual", tech=("Python",), age=timedelta(days=1))
    await offer(session, "Old Expired", tech=("Python",), expired=True)


async def titles(session: AsyncSession, **filters: object) -> list[str]:
    query = OfferFilters(**filters)  # type: ignore[arg-type]
    found, total = await browse_offers(session, query, NOW, limit=50, private=True)
    assert total == len(found)
    return [o.title for o in found]


async def test_newest_first_and_expired_hidden(db_session: AsyncSession) -> None:
    await catalogue(db_session)
    assert await titles(db_session) == ["Python Senior", "Demo Python", "Java Mid", "Go Hourly"]


async def test_each_filter(db_session: AsyncSession) -> None:
    await catalogue(db_session)
    assert await titles(db_session, source=REAL_SOURCES) == [
        "Python Senior",
        "Java Mid",
        "Go Hourly",
    ]
    assert await titles(db_session, source="arbeitnow") == ["Java Mid"]
    # whole technology names, any case: "python" does not match "python-dateutil"
    assert await titles(db_session, technology="PYTHON") == ["Python Senior", "Demo Python"]
    assert await titles(db_session, technology="50%_") == []  # LIKE wildcards are escaped
    assert await titles(db_session, seniority="senior") == ["Python Senior", "Go Hourly"]
    assert await titles(db_session, work_mode=WorkMode.HYBRID) == ["Java Mid"]
    # top of the range (or the lower bound when that is all there is)
    assert await titles(db_session, salary_from=24000) == ["Python Senior", "Go Hourly"]
    assert await titles(db_session, added_within=timedelta(days=7)) == [
        "Python Senior", "Demo Python", "Java Mid",
    ]  # fmt: skip
    assert await titles(
        db_session, source=REAL_SOURCES, technology="python", work_mode=WorkMode.REMOTE
    ) == ["Python Senior"]


async def test_filter_options_come_from_active_offers(db_session: AsyncSession) -> None:
    await catalogue(db_session)
    options = await filter_options(db_session, private=True)
    assert dict(options.sources) == {"nofluffjobs": 1, "arbeitnow": 1, "remotive": 1, "manual": 1}
    assert options.technologies[0] == ("Python", 2)  # the expired offer is not counted
    assert options.seniorities == ["mid", "senior"]


async def test_pagination_counts_all_matches(db_session: AsyncSession) -> None:
    await catalogue(db_session)
    page2, total = await browse_offers(
        db_session, OfferFilters(), NOW, limit=3, offset=3, private=True
    )
    assert total == 4 and [o.title for o in page2] == ["Go Hourly"]


# --- the page ---


async def logged_in(client: AsyncClient, session: AsyncSession, *, owner: bool = False) -> None:
    cv = await make_user_with_cv(session, owner=owner)
    login_as(client, cv.user_id)


async def test_page_requires_login(client: AsyncClient) -> None:
    assert (await client.get("/app/offers")).status_code == 303


async def test_page_lists_filters_and_links_without_descriptions(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await catalogue(db_session)
    await logged_in(client, db_session, owner=True)  # "Python Senior" comes from a portal

    html = (await client.get("/app/offers?tech=python&mode=remote")).text

    assert "Python Senior" in html and "Demo Python" in html  # production default: all
    assert "Java Mid" not in html
    assert 'href="https://nofluffjobs.example/python-senior"' in html
    assert "20\u00a0000\u201328\u00a0000 PLN" in html
    assert SECRET not in html
    assert 'value="python"' in html  # the form keeps the filter


async def test_local_default_shows_real_offers_and_form_can_widen(
    client: AsyncClient, db_session: AsyncSession, app_settings: Settings
) -> None:
    app_settings.environment = "local"
    await catalogue(db_session)
    await logged_in(client, db_session)

    default = (await client.get("/app/offers")).text
    everything = (await client.get("/app/offers?source=")).text

    assert "Python Senior" in default and "Demo Python" not in default
    assert f'value="{REAL_SOURCES}" selected' in default
    assert "Demo Python" in everything


async def test_bad_filter_values_are_ignored(client: AsyncClient, db_session: AsyncSession) -> None:
    await catalogue(db_session)
    await logged_in(client, db_session)
    response = await client.get("/app/offers?mode=flying&salary_from=abc&added=century")
    assert response.status_code == 200 and "Go Hourly" in response.text
    assert (await client.get("/app/offers?page=0")).status_code == 422
