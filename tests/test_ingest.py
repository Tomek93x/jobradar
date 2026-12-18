"""Running sources: upsert, cross-portal dedup, updates, expiry, blocks, history (no network)."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from jobradar import worker
from jobradar.cli import build_parser
from jobradar.config import Settings
from jobradar.models import FetchRun, JobOffer, OfferLink
from jobradar.queue import EMBED_OFFERS
from jobradar.services.ingest import (
    fingerprint,
    next_polish_midnight,
    run_enabled_sources,
    run_source,
)
from jobradar.sources.adapters import NoFluffJobs
from jobradar.sources.base import BaseSource
from jobradar.sources.http import PoliteClient
from tests.conftest import FakeJobQueue
from tests.factories import make_company, make_offer

FIXTURES = Path(__file__).parent / "fixtures" / "sources"
NOW = datetime(2026, 12, 8, 10, 0, tzinfo=UTC)
NFJ = "https://nofluffjobs.com/pl/job/"
SLUGS = {
    "python-developer-acme-software-warszawa": "Python Developer",
    "data-engineer-globex-krakow": "Data Engineer",
    "senior-java-developer-initech-remote": "Senior Java Developer",
}


def fixture(path: str) -> str:
    return (FIXTURES / path).read_text("utf-8")


class Site:
    """A fake web: routes by host + path, editable between runs; counts requests."""

    def __init__(self, routes: dict[str, httpx.Response | str]) -> None:
        self.routes = routes
        self.paths: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        key = f"{request.url.host}{request.url.path}"
        self.paths.append(key)
        body = self.routes.get(key)
        if body is None:
            return httpx.Response(404)
        if isinstance(body, httpx.Response):
            return body
        kind = "application/json" if body.lstrip().startswith("{") else "text/html"
        return httpx.Response(200, text=body, headers={"content-type": kind})


def nfj_site(salary_max: int = 24000) -> Site:
    offer = fixture("nofluffjobs/offer.html").replace(
        '"maxValue": 24000', f'"maxValue": {salary_max}'
    )
    routes: dict[str, httpx.Response | str] = {
        "nofluffjobs.com/robots.txt": fixture("robots/nofluffjobs.txt")
    }
    routes |= {
        f"nofluffjobs.com/pl/{c}": fixture("nofluffjobs/listing.html")
        for c in NoFluffJobs.categories
    }
    for slug, title in SLUGS.items():
        routes[f"nofluffjobs.com/pl/job/{slug}"] = offer.replace(
            '"title": "Python Developer"', f'"title": "{title}"'
        )
    return Site(routes)


def jjit_site() -> Site:
    return Site(
        {
            "justjoin.it/robots.txt": fixture("robots/justjoinit.txt"),
            "justjoin.it/job-offers/all-locations/python": fixture("justjoinit/listing.html"),
            "justjoin.it/job-offers/all-locations/data": "<html></html>",
            "justjoin.it/job-offers/all-locations/devops": "<html></html>",
            "justjoin.it/job-offers/all-locations/ai": "<html></html>",
            "justjoin.it/job-offer/acme-python-developer-warszawa": fixture(
                "justjoinit/offer.html"
            ),
            "justjoin.it/job-offer/globex-data-engineer-krakow-data-1a2b3c4d": fixture(
                "justjoinit/offer.html"
            ).replace('"title": "Python Developer"', '"title": "Go Developer"'),  # JJIT only
        }
    )


def factory(site: Site, calls: list[str] | None = None):  # type: ignore[no-untyped-def]
    def make(source: BaseSource) -> PoliteClient:
        if calls is not None:
            calls.append(source.info.name)
        return PoliteClient(
            source.info.name,
            contact="owner@example.com",
            delay_seconds=0,
            max_requests=50,
            check_robots=source.check_robots,
            transport=httpx.MockTransport(site),
        )

    return make


@pytest.fixture
def local() -> Settings:
    return Settings(_env_file=None, environment="local", fetch_contact="owner@example.com")


async def count(session: AsyncSession, model: type) -> int:
    return (await session.execute(select(func.count()).select_from(model))).scalar_one()


async def offer_by_title(session: AsyncSession, title: str) -> JobOffer:
    return (await session.execute(select(JobOffer).where(JobOffer.title == title))).scalar_one()


# --- storing ---


async def test_first_run_stores_offers_links_history_and_enqueues_embeddings(
    db_session: AsyncSession, job_queue: FakeJobQueue, local: Settings
) -> None:
    run = await run_source(
        db_session, "nofluffjobs", local, job_queue, client_factory=factory(nfj_site()), now=NOW
    )

    assert (run.status, run.created, run.updated, run.errors) == ("ok", 3, 0, 0)
    assert run.requests == 1 + len(NoFluffJobs.categories) + 3  # robots + listings + offers
    offer = await offer_by_title(db_session, "Python Developer")
    assert offer.source == "nofluffjobs" and offer.company_id is not None
    assert offer.source_url == NFJ + "python-developer-acme-software-warszawa"
    assert offer.technologies == ["Python", "FastAPI", "PostgreSQL", "Docker"]
    assert offer.fingerprint and offer.content_hash and offer.last_seen_at == NOW
    assert offer.embedding is None
    assert await count(db_session, OfferLink) == 3
    stored = (await db_session.execute(select(FetchRun))).scalar_one()
    assert stored.finished_at is not None and stored.offers_seen == 3
    (job,) = job_queue.jobs
    assert job[0] == EMBED_OFFERS and len(job[1][0]) == 3


async def test_next_run_only_confirms_known_offers(
    db_session: AsyncSession, job_queue: FakeJobQueue, local: Settings
) -> None:
    site = nfj_site()
    await run_source(
        db_session, "nofluffjobs", local, job_queue, client_factory=factory(site), now=NOW
    )
    site.paths.clear()

    run = await run_source(
        db_session, "nofluffjobs", local, job_queue, client_factory=factory(site),
        now=NOW + timedelta(hours=1), force=True,
    )  # fmt: skip

    assert (run.created, run.updated, run.offers_seen) == (0, 0, 3)
    assert not any("/pl/job/" in p for p in site.paths)  # offer pages not fetched again
    offer = await offer_by_title(db_session, "Data Engineer")
    assert offer.last_seen_at == NOW + timedelta(hours=1)
    assert len(job_queue.jobs) == 1  # nothing new to embed


async def test_changed_offer_is_updated_and_re_embedded(
    db_session: AsyncSession, job_queue: FakeJobQueue, local: Settings
) -> None:
    await run_source(
        db_session, "nofluffjobs", local, job_queue, client_factory=factory(nfj_site()), now=NOW
    )
    offer = await offer_by_title(db_session, "Python Developer")
    offer_id = offer.id
    offer.embedding = [0.0] * 1024
    await db_session.flush()

    later = NOW + timedelta(hours=25)  # known offers are re-checked once a day
    run = await run_source(
        db_session, "nofluffjobs", local, job_queue,
        client_factory=factory(nfj_site(salary_max=26000)), now=later,
    )  # fmt: skip

    assert (run.created, run.updated) == (0, 3)
    await db_session.refresh(offer)
    assert offer.salary_max == 26000 and offer.embedding is None
    assert offer_id in job_queue.jobs[-1][1][0]


# --- cross-portal duplicates ---


async def test_same_offer_on_two_portals_is_one_record_with_two_links(
    db_session: AsyncSession, job_queue: FakeJobQueue, local: Settings
) -> None:
    local.fetch_sources = "nofluffjobs,justjoinit"
    await run_source(
        db_session, "nofluffjobs", local, job_queue, client_factory=factory(nfj_site()), now=NOW
    )

    run = await run_source(
        db_session, "justjoinit", local, job_queue, client_factory=factory(jjit_site()), now=NOW
    )

    assert (run.created, run.linked) == (1, 1)  # Go Developer is new, Python Developer linked
    offer = await offer_by_title(db_session, "Python Developer")
    links = (
        await db_session.execute(select(OfferLink.source).where(OfferLink.offer_id == offer.id))
    ).scalars()
    assert sorted(links) == ["justjoinit", "nofluffjobs"]
    assert await count(db_session, JobOffer) == 4


def test_fingerprint_ignores_legal_forms_case_diacritics_and_city_language() -> None:
    a = fingerprint("Acme Software Sp. z o.o.", "Python Developer", "Warszawa")
    assert a == fingerprint("ACME Software", "python  developer", "Warsaw, Mazowieckie")
    assert a != fingerprint("Acme Software", "Python Developer", "Kraków")
    assert fingerprint("Żabka S.A.", "Data Engineer", "Łódź") == fingerprint(
        "Zabka", "Data Engineer", "Lodz"
    )


# --- blocks, lock, interval ---


async def test_block_stops_the_source_until_polish_midnight(
    db_session: AsyncSession, job_queue: FakeJobQueue, local: Settings
) -> None:
    site = nfj_site()
    site.routes[f"nofluffjobs.com/pl/{NoFluffJobs.categories[0]}"] = httpx.Response(
        403, text=fixture("common/cloudflare_challenge.html"), headers={"content-type": "text/html"}
    )

    run = await run_source(
        db_session, "nofluffjobs", local, job_queue, client_factory=factory(site), now=NOW
    )

    assert run.status == "stopped" and "blokada" in (run.stop_reason or "")
    assert run.disabled_until == datetime(2026, 12, 8, 23, 0, tzinfo=UTC)  # 00:00 CET
    assert run.requests == 2  # robots.txt + the blocked page, nothing after

    calls: list[str] = []
    later = await run_source(
        db_session, "nofluffjobs", local, job_queue,
        client_factory=factory(nfj_site(), calls), now=NOW + timedelta(hours=3), force=True,
    )  # fmt: skip
    assert later.status == "skipped" and "wyłączone" in (later.stop_reason or "")
    assert calls == []  # not even robots.txt was requested


def test_next_polish_midnight_handles_summer_time() -> None:
    summer = datetime(2026, 7, 1, 21, 30, tzinfo=UTC)  # 23:30 in Warsaw (CEST)
    assert next_polish_midnight(summer) == datetime(2026, 7, 1, 22, 0, tzinfo=UTC)


def production(fetch_sources: str) -> Settings:
    return Settings(
        _env_file=None, environment="production", fetch_contact="x@y.pl",
        fetch_sources=fetch_sources,
    )  # fmt: skip


def portals_site() -> Site:
    return Site(nfj_site().routes | jjit_site().routes)


async def test_scrapers_run_in_production(
    db_session: AsyncSession, job_queue: FakeJobQueue
) -> None:
    run = await run_source(
        db_session, "nofluffjobs", production("nofluffjobs"), job_queue,
        client_factory=factory(nfj_site()), now=NOW,
    )  # fmt: skip

    assert run.status == "ok" and run.created == 3
    assert await count(db_session, JobOffer) == 3


async def test_hourly_fetch_runs_only_the_portals_listed_in_fetch_sources(
    db_session: AsyncSession, job_queue: FakeJobQueue
) -> None:
    calls: list[str] = []

    runs = await run_enabled_sources(
        db_session, production("justjoinit"), job_queue,
        client_factory=factory(portals_site(), calls), now=NOW,
    )  # fmt: skip

    assert [(r.source, r.status) for r in runs] == [("justjoinit", "ok")]
    assert calls == ["justjoinit"]  # No Fluff Jobs is not listed: not even robots.txt


async def test_hourly_fetch_scrapes_portals_only_every_few_hours(
    db_session: AsyncSession, job_queue: FakeJobQueue
) -> None:
    settings = production("nofluffjobs")
    calls: list[str] = []

    async def hourly(at: datetime) -> list[str]:
        runs = await run_enabled_sources(
            db_session, settings, job_queue, client_factory=factory(nfj_site(), calls), now=at
        )
        return [r.status for r in runs]

    assert await hourly(NOW) == ["ok"]
    assert await hourly(NOW + timedelta(hours=1)) == []  # passed over, nothing recorded
    assert await hourly(NOW + timedelta(hours=5)) == []
    assert await hourly(NOW + timedelta(hours=6, minutes=1)) == ["ok"]
    assert calls == ["nofluffjobs", "nofluffjobs"]
    assert await count(db_session, FetchRun) == 2


async def test_failing_portal_is_an_error_run_and_the_others_still_run(
    db_session: AsyncSession, job_queue: FakeJobQueue
) -> None:
    site = portals_site()
    site.routes[f"nofluffjobs.com/pl/{NoFluffJobs.categories[0]}"] = httpx.Response(500)

    runs = await run_enabled_sources(
        db_session, production("nofluffjobs,justjoinit"), job_queue,
        client_factory=factory(site), now=NOW,
    )  # fmt: skip

    assert [(r.source, r.status) for r in runs] == [("nofluffjobs", "error"), ("justjoinit", "ok")]
    assert "HTTP 500" in (runs[0].stop_reason or "")


async def test_api_sources_respect_their_minimum_interval(
    db_session: AsyncSession, job_queue: FakeJobQueue
) -> None:
    settings = Settings(_env_file=None, environment="production")
    site = Site({"remotive.com/api/remote-jobs": fixture("remotive/jobs.json")})

    first = await run_source(
        db_session, "remotive", settings, job_queue, client_factory=factory(site), now=NOW
    )
    soon = await run_source(
        db_session, "remotive", settings, job_queue,
        client_factory=factory(site), now=NOW + timedelta(hours=2),
    )  # fmt: skip
    forced = await run_source(
        db_session, "remotive", settings, job_queue,
        client_factory=factory(site), now=NOW + timedelta(hours=2), force=True,
    )  # fmt: skip

    assert (first.status, first.created) == ("ok", 2)
    assert soon.status == "skipped" and "za wcześnie" in (soon.stop_reason or "")
    assert forced.status == "ok"


async def test_missing_keys_are_recorded_as_skipped(
    db_session: AsyncSession, job_queue: FakeJobQueue
) -> None:
    run = await run_source(db_session, "adzuna", Settings(_env_file=None), job_queue, now=NOW)
    assert run.status == "skipped" and "ADZUNA" in (run.stop_reason or "")
    keyed = Settings(_env_file=None, adzuna_app_id="i", adzuna_app_key=SecretStr("k"))
    site = Site({"api.adzuna.com/v1/api/jobs/pl/search/1": fixture("adzuna/page1.json")})
    run = await run_source(
        db_session, "adzuna", keyed, job_queue, client_factory=factory(site), now=NOW
    )
    assert (run.status, run.created) == ("ok", 2)


# --- expiry ---


async def test_offers_gone_for_days_or_past_valid_through_expire(
    db_session: AsyncSession, job_queue: FakeJobQueue
) -> None:
    company = await make_company(db_session)
    stale = await make_offer(db_session, company, title="Stale")
    stale.source, stale.last_seen_at = "nofluffjobs", NOW - timedelta(days=4)
    ended = await make_offer(db_session, company, title="Ended")
    ended.source, ended.last_seen_at = "remotive", NOW
    ended.valid_through = NOW - timedelta(days=1)
    fresh = await make_offer(db_session, company, title="Fresh")
    fresh.source, fresh.last_seen_at = "remotive", NOW - timedelta(days=1)
    seed = await make_offer(db_session, company, title="Seed")
    seed.last_seen_at = NOW - timedelta(days=30)
    await db_session.flush()
    site = Site({"remotive.com/api/remote-jobs": '{"jobs": []}'})

    run = await run_source(
        db_session, "remotive", Settings(_env_file=None), job_queue,
        client_factory=factory(site), now=NOW,
    )  # fmt: skip

    assert run.expired == 2
    for offer, expired in ((stale, True), (ended, True), (fresh, False), (seed, False)):
        await db_session.refresh(offer)
        assert (offer.expired_at is not None) is expired, offer.title


async def test_offer_seen_again_is_reactivated(
    db_session: AsyncSession, job_queue: FakeJobQueue, local: Settings
) -> None:
    await run_source(
        db_session, "nofluffjobs", local, job_queue, client_factory=factory(nfj_site()), now=NOW
    )
    offer = await offer_by_title(db_session, "Python Developer")
    offer.expired_at = NOW
    await db_session.flush()

    await run_source(
        db_session, "nofluffjobs", local, job_queue,
        client_factory=factory(nfj_site()), now=NOW + timedelta(hours=1), force=True,
    )  # fmt: skip

    await db_session.refresh(offer)
    assert offer.expired_at is None


# --- wiring ---


def test_worker_fetches_hourly_and_cli_has_fetch_command() -> None:
    names = {job.name for job in worker.WorkerSettings.cron_jobs}
    assert "cron:fetch_offers" in names
    fetch_job = next(j for j in worker.WorkerSettings.cron_jobs if j.name == "cron:fetch_offers")
    assert fetch_job.minute == {5} and fetch_job.unique
    args = build_parser().parse_args(["fetch", "--source", "nofluffjobs", "--force"])
    assert (args.command, args.source, args.force) == ("fetch", "nofluffjobs", True)


async def test_justjoinit_listing_refused_stops_the_portal(
    db_session: AsyncSession, job_queue: FakeJobQueue, local: Settings
) -> None:
    """A 403 on the first category listing is a block: no offer page is requested and the
    source rests until midnight (as on 2026-12-08, when the sitemap host refused robots.txt)."""
    site = Site(
        {
            "justjoin.it/robots.txt": fixture("robots/justjoinit.txt"),
            "justjoin.it/job-offers/all-locations/python": httpx.Response(403, text="Forbidden"),
        }
    )

    run = await run_source(
        db_session, "justjoinit", local, job_queue, client_factory=factory(site), now=NOW
    )

    assert run.status == "stopped" and run.requests == 2
    assert "HTTP 403" in (run.stop_reason or "")
    assert run.disabled_until == datetime(2026, 12, 8, 23, 0, tzinfo=UTC)
    assert not any("/job-offer/" in p for p in site.paths)


async def test_hourly_fetch_passes_over_sources_waiting_for_keys(
    db_session: AsyncSession, job_queue: FakeJobQueue
) -> None:
    """Adzuna can be enabled before its keys exist: no run (and no error) is recorded for it."""
    production = Settings(
        _env_file=None, environment="production", fetch_sources="adzuna,nofluffjobs"
    )

    runs = await run_enabled_sources(db_session, production, job_queue)

    assert [(r.source, r.status) for r in runs] == [("nofluffjobs", "skipped")]
    sources = (await db_session.scalars(select(FetchRun.source))).all()
    assert sources == ["nofluffjobs"]
