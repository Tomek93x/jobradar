"""Adapters on recorded / documented responses (see tests/fixtures/sources/README.md)."""

from collections.abc import Collection
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from pydantic import SecretStr

from jobradar.config import Settings
from jobradar.models import WorkMode
from jobradar.sources.adapters import JustJoinIt, NoFluffJobs
from jobradar.sources.base import (
    BaseSource,
    FetchedOffer,
    SourceUnavailableError,
)
from jobradar.sources.http import PoliteClient
from jobradar.sources.registry import create_source, enabled_names, statuses

FIXTURES = Path(__file__).parent / "fixtures" / "sources"


def fixture(path: str) -> str:
    return (FIXTURES / path).read_text("utf-8")


class Router:
    """Canned responses by host + path (query ignored); records requested URLs."""

    def __init__(self, routes: dict[str, str]) -> None:
        self.routes = routes
        self.urls: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        key = f"{request.url.host}{request.url.path}"
        self.urls.append(str(request.url))
        if key not in self.routes:
            return httpx.Response(404)
        body = self.routes[key]
        kind = "application/json" if body.lstrip().startswith("{") else "text/html"
        if key.endswith(".xml"):
            kind = "application/xml"
        return httpx.Response(200, text=body, headers={"content-type": kind})


def settings(**extra: object) -> Settings:
    values: dict[str, object] = {
        "environment": "local",
        "fetch_contact": "owner@example.com",
        "fetch_delay_seconds": 0,
        "fetch_max_requests": 50,
    }
    values.update(extra)
    return Settings(_env_file=None, **values)  # type: ignore[arg-type]


async def run(
    source: BaseSource, router: Router, known: Collection[str] = ()
) -> list[FetchedOffer | str]:
    http = PoliteClient(
        source.info.name,
        contact="owner@example.com",
        delay_seconds=0,
        max_requests=50,
        check_robots=source.check_robots,
        transport=httpx.MockTransport(router),
    )
    async with http:
        return [item async for item in source.fetch(http, known)]


def offers(items: list[FetchedOffer | str]) -> list[FetchedOffer]:
    return [i for i in items if isinstance(i, FetchedOffer)]


# --- No Fluff Jobs (recorded structure) ---


def nfj_router() -> Router:
    listing = fixture("nofluffjobs/listing.html")
    offer = fixture("nofluffjobs/offer.html")
    routes = {"nofluffjobs.com/robots.txt": fixture("robots/nofluffjobs.txt")}
    routes |= {f"nofluffjobs.com/pl/{c}": listing for c in NoFluffJobs.categories}
    routes |= {
        f"nofluffjobs.com/pl/job/{slug}": offer
        for slug in (
            "python-developer-acme-software-warszawa",
            "data-engineer-globex-krakow",
            "senior-java-developer-initech-remote",
        )
    }
    return Router(routes)


async def test_nofluffjobs_parses_json_ld_offers() -> None:
    router = nfj_router()
    items = await run(create_source("nofluffjobs", settings()), router)

    found = offers(items)
    assert len(found) == 3  # the same 3 links on every category page are fetched once
    offer = found[0]
    assert offer.url == "https://nofluffjobs.com/pl/job/python-developer-acme-software-warszawa"
    assert offer.title == "Python Developer"
    assert offer.company == "Acme Software Sp. z o.o."
    assert offer.location == "Warszawa"
    assert (offer.salary_min, offer.salary_max, offer.salary_currency) == (18000, 24000, "PLN")
    assert offer.seniority == "mid"
    assert offer.technologies == ["Python", "FastAPI", "PostgreSQL", "Docker"]
    assert offer.description.startswith("Synthetic description: build FastAPI")
    assert offer.published_at == datetime(2026, 11, 30, tzinfo=UTC)
    assert "robots.txt" in router.urls[0]


async def test_nofluffjobs_skips_known_offers_and_only_marks_them_seen() -> None:
    known = {"https://nofluffjobs.com/pl/job/data-engineer-globex-krakow"}
    router = nfj_router()

    items = await run(create_source("nofluffjobs", settings()), router, known)

    assert known.pop() in items
    assert len(offers(items)) == 2
    assert not any("data-engineer-globex" in url for url in router.urls)


async def test_nofluffjobs_recorded_offer_with_a_single_hourly_rate() -> None:
    """Live NFJ pages publish one salary value (not a range) per hour in JSON-LD."""
    slug = "python-developer-acme-software-warszawa"
    router = nfj_router()
    router.routes[f"nofluffjobs.com/pl/job/{slug}"] = fixture("nofluffjobs/offer_single_value.html")

    found = offers(await run(create_source("nofluffjobs", settings()), router))

    offer = next(o for o in found if o.url.endswith(slug))
    assert (offer.title, offer.company, offer.location) == (
        "Python Backend Engineer",
        "Example Systems",
        "Kraków",
    )
    assert (offer.salary_min, offer.salary_max, offer.salary_currency) == (
        130 * 168,
        130 * 168,
        "PLN",
    )
    assert offer.seniority == "mid" and offer.work_mode is WorkMode.HYBRID
    assert offer.technologies[:3] == ["Python", "REST API", "Data models"]
    assert offer.published_at == datetime(2026, 12, 2, tzinfo=UTC)


# --- Just Join IT: category listings, then offer pages ---


def jjit_router(offer_page: str) -> Router:
    listing = fixture("justjoinit/listing.html")
    return Router(
        {
            "justjoin.it/robots.txt": fixture("robots/justjoinit.txt"),
            "justjoin.it/job-offers/all-locations/python": listing,
            "justjoin.it/job-offers/all-locations/data": listing,  # same offers again
            "justjoin.it/job-offers/all-locations/devops": "<html></html>",
            "justjoin.it/job-offers/all-locations/ai": "<html></html>",
            "justjoin.it/job-offer/acme-python-developer-warszawa": offer_page,
            "justjoin.it/job-offer/globex-data-engineer-krakow-data-1a2b3c4d": offer_page,
        }
    )


async def test_justjoinit_reads_category_listings_then_offers() -> None:
    router = jjit_router(fixture("justjoinit/offer.html"))

    found = offers(await run(create_source("justjoinit", settings()), router))

    assert [o.url for o in found] == [
        "https://justjoin.it/job-offer/acme-python-developer-warszawa",
        "https://justjoin.it/job-offer/globex-data-engineer-krakow-data-1a2b3c4d",
    ]  # each offer once, although it is listed twice in two categories
    offer = found[0]
    assert (offer.salary_min, offer.salary_max) == (120 * 168, 150 * 168)  # hourly -> monthly
    assert offer.seniority == "senior" and offer.work_mode is WorkMode.HYBRID
    assert offer.technologies == ["Python", "FastAPI", "PostgreSQL"]
    listings = [u for u in router.urls if "/job-offers/" in u]
    assert [u.rsplit("/", 1)[1] for u in listings] == ["python", "data", "devops", "ai"]
    assert not any("sitemaps" in u for u in router.urls)  # the sitemap host refuses robots.txt


async def test_justjoinit_recorded_offer_page() -> None:
    """Live structure (2026-12-17): no skills or level fields; hourly rate in baseSalary."""
    found = offers(
        await run(create_source("justjoinit", settings()), jjit_router(
            fixture("justjoinit/offer_recorded.html")
        ))
    )  # fmt: skip

    offer = found[0]
    assert (offer.title, offer.company, offer.location) == (
        "Junior Python Engineer",
        "Acme Labs",
        "Warszawa",
    )
    assert (offer.salary_min, offer.salary_max, offer.salary_currency) == (
        60 * 168,
        80 * 168,
        "PLN",
    )
    assert offer.seniority == "junior" and offer.work_mode is WorkMode.HYBRID
    assert offer.published_at == datetime(2026, 11, 27, 16, 56, 55, 367383, tzinfo=UTC)


async def test_known_justjoinit_offers_are_only_confirmed() -> None:
    router = jjit_router(fixture("justjoinit/offer.html"))
    known = {"https://justjoin.it/job-offer/acme-python-developer-warszawa"}

    items = await run(create_source("justjoinit", settings()), router, known)

    assert items[0] == "https://justjoin.it/job-offer/acme-python-developer-warszawa"
    assert not any(u.endswith("acme-python-developer-warszawa") for u in router.urls)


# --- official APIs (synthetic, documented format) ---


async def test_arbeitnow_keeps_it_offers_in_poland_across_pages() -> None:
    router = Router({})  # only records URLs; pages come from `pages`
    pages = iter([fixture("arbeitnow/page1.json"), fixture("arbeitnow/page2.json")])

    def handler(request: httpx.Request) -> httpx.Response:
        router.urls.append(str(request.url))
        return httpx.Response(200, text=next(pages), headers={"content-type": "application/json"})

    source = create_source("arbeitnow", settings(environment="production"))
    http = PoliteClient(
        "arbeitnow",
        contact=None,
        delay_seconds=0,
        max_requests=10,
        check_robots=False,
        transport=httpx.MockTransport(handler),
    )
    async with http:
        found = [i async for i in source.fetch(http, ())]

    assert [o.title for o in offers(found)] == ["Backend Engineer (Go)", "Data Engineer"]
    assert offers(found)[1].work_mode is WorkMode.REMOTE
    assert [u.split("?")[1] for u in router.urls] == ["page=1", "page=2"]


async def test_arbeitnow_can_also_take_remote_offers_from_europe() -> None:
    pages = iter([fixture("arbeitnow/page1.json"), fixture("arbeitnow/page2.json")])

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=next(pages), headers={"content-type": "application/json"})

    source = create_source(
        "arbeitnow", settings(environment="production", arbeitnow_remote_europe=True)
    )
    http = PoliteClient(
        "arbeitnow",
        contact=None,
        delay_seconds=0,
        max_requests=10,
        check_robots=False,
        transport=httpx.MockTransport(handler),
    )
    async with http:
        found = offers([i async for i in source.fetch(http, ())])

    # The remote Berlin offer joins; the Polish ones keep their location; Sales stays out.
    assert [(o.title, o.location) for o in found] == [
        ("Backend Engineer (Go)", "Warsaw, Poland"),
        ("Python Developer", "Zdalnie (UE) · Berlin"),
        ("Data Engineer", "Kraków"),
    ]
    assert found[1].work_mode is WorkMode.REMOTE


@pytest.mark.parametrize(
    ("location", "remote", "kept_as"),
    [
        ("Remote", True, "Zdalnie (UE)"),
        ("Remote - Europe", True, "Zdalnie (UE)"),
        ("Munich", True, "Zdalnie (UE) · Munich"),
        ("Remote - USA", True, None),  # remote, but not from Europe
        ("Munich", False, None),  # on site abroad
    ],
)
def test_arbeitnow_remote_europe_filter(location: str, remote: bool, kept_as: str | None) -> None:
    source = create_source(
        "arbeitnow", settings(environment="production", arbeitnow_remote_europe=True)
    )
    job = {"title": "Python Developer", "company_name": "Acme", "url": "https://x.example/1",
           "location": location, "remote": remote, "tags": ["Python"]}  # fmt: skip
    offer = source._offer(job)  # type: ignore[attr-defined]
    assert (offer.location if offer else None) == kept_as


async def test_remotive_keeps_jobs_open_to_poland() -> None:
    router = Router({"remotive.com/api/remote-jobs": fixture("remotive/jobs.json")})
    found = offers(await run(create_source("remotive", settings(environment="production")), router))
    assert [o.title for o in found] == ["Senior Django Developer", "Python Engineer"]
    assert all(o.work_mode is WorkMode.REMOTE for o in found)
    assert "category=software-dev" in router.urls[0]


async def test_remotive_recorded_response_keeps_only_it_jobs_open_to_poland() -> None:
    """The live API ignores ?category=: 15 jobs of all kinds came back, 4 are IT and open to PL."""
    router = Router({"remotive.com/api/remote-jobs": fixture("remotive/jobs_recorded.json")})
    found = offers(await run(create_source("remotive", settings(environment="production")), router))
    assert [o.title for o in found] == [
        "Tier III Service Desk Engineer",
        "Full-Stack Developer",
        "Senior Data Engineer",
        "Senior React Full-stack Developer",
    ]


async def test_arbeitnow_recorded_page_keeps_only_the_offer_open_to_poland() -> None:
    router = Router(
        {"www.arbeitnow.com/api/job-board-api": fixture("arbeitnow/page_recorded.json")}
    )
    found = offers(
        await run(create_source("arbeitnow", settings(environment="production")), router)
    )
    assert [o.title for o in found] == ["Software Engineer, Treasury"]
    assert found[0].work_mode is WorkMode.REMOTE
    assert len(router.urls) == 1  # links.next is null: no second page


async def test_adzuna_maps_yearly_salary_and_needs_keys() -> None:
    with pytest.raises(SourceUnavailableError, match="ADZUNA"):
        create_source("adzuna", settings())
    source = create_source(
        "adzuna",
        settings(environment="production", adzuna_app_id="id", adzuna_app_key=SecretStr("key")),
    )
    router = Router({"api.adzuna.com/v1/api/jobs/pl/search/1": fixture("adzuna/page1.json")})

    found = offers(await run(source, router))

    assert [o.title for o in found] == ["Programista Java (hybrydowo)", "Tester QA"]
    java = found[0]
    assert (java.salary_min, java.salary_max, java.salary_currency) == (15000, 20000, "PLN")
    assert java.work_mode is WorkMode.HYBRID
    assert "app_key=key" in router.urls[0] and "category=it-jobs" in router.urls[0]


# --- registry ---


@pytest.mark.parametrize("adapter", [NoFluffJobs, JustJoinIt])
def test_scrapers_can_run_in_production(adapter: type[BaseSource]) -> None:
    """Owner's decision 2026-12-18: the scrapers run on the server too; their offers stay
    private to the owner (tests/test_private_offers.py)."""
    source = create_source(adapter.info.name, settings(environment="production"))
    assert isinstance(source, adapter) and source.check_robots
    assert source.min_interval == timedelta(hours=6)  # every few hours, never hourly


@pytest.mark.parametrize("name", ["nofluffjobs", "justjoinit"])
def test_portals_are_enabled_only_when_listed_in_fetch_sources(name: str) -> None:
    unlisted = settings(environment="production", fetch_sources="arbeitnow,adzuna")
    listed = settings(environment="production", fetch_sources=f"arbeitnow,adzuna,{name}")

    assert name not in enabled_names(unlisted)
    assert name in enabled_names(listed)
    status = {s.info.name: s for s in statuses(listed)}[name]
    assert status.enabled and status.available
    assert not {s.info.name: s for s in statuses(unlisted)}[name].enabled


@pytest.mark.parametrize("adapter", [NoFluffJobs, JustJoinIt])
def test_scrapers_still_need_a_contact(adapter: type[BaseSource]) -> None:
    with pytest.raises(SourceUnavailableError, match="JOBRADAR_FETCH_CONTACT"):
        create_source(adapter.info.name, settings(environment="production", fetch_contact=None))


def test_nofluffjobs_reads_only_the_python_listing() -> None:
    assert NoFluffJobs.listings == ("https://nofluffjobs.com/pl/Python?page=2",)


def test_rocketjobs_is_covered_by_justjoinit() -> None:
    """Live check 2026-12-17: the IT category of rocketjobs.pl redirects to justjoin.it."""
    with pytest.raises(SourceUnavailableError, match="Just Join IT"):
        create_source("rocketjobs", settings())


@pytest.mark.parametrize("name", ["pracuj", "theprotocol", "bulldogjob"])
def test_cloudflare_portals_are_unavailable_everywhere(name: str) -> None:
    with pytest.raises(SourceUnavailableError, match="Cloudflare"):
        create_source(name, settings())


def test_sources_available_in_production() -> None:
    production = settings(
        environment="production",
        fetch_sources="nofluffjobs,justjoinit,arbeitnow,remotive,adzuna,pracuj",
    )
    available = {s.info.name for s in statuses(production) if s.available}
    assert available == {"nofluffjobs", "justjoinit", "arbeitnow", "remotive"}  # adzuna: keys
    assert enabled_names(production) == [
        "nofluffjobs",
        "justjoinit",
        "arbeitnow",
        "remotive",
        "adzuna",
        "pracuj",
    ]


def test_unknown_source_names_are_ignored_in_settings() -> None:
    assert enabled_names(settings(fetch_sources="arbeitnow, linkedin ,REMOTIVE")) == [
        "arbeitnow",
        "remotive",
    ]
