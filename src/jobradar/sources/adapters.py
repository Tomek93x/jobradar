"""Adapters of the job sources that can be used (see docs/sources.md for the others)."""

import re
from collections.abc import AsyncIterator, Collection
from datetime import timedelta
from typing import Any, ClassVar

from jobradar.config import Settings
from jobradar.models import WorkMode
from jobradar.sources.base import (
    BaseSource,
    FetchedOffer,
    PortalSource,
    SourceNotConfiguredError,
)
from jobradar.sources.catalog import CATALOG
from jobradar.sources.http import PoliteClient
from jobradar.sources.jsonld import job_postings, offer_from_posting
from jobradar.sources.normalize import (
    clean,
    fold,
    html_to_text,
    looks_like_it,
    mentions_poland,
    parse_date,
    salary_range,
    seniority_from,
    technologies_from,
    work_mode_from,
)

# A fetched item is a full offer, or the URL of a known offer that is still listed
# (it only refreshes last_seen_at, saving a request for its detail page).
Item = FetchedOffer | str


async def _offer_page(
    http: PoliteClient, source: str, url: str, *, it_only: bool = False
) -> FetchedOffer | None:
    page = await http.get_text(url)
    for posting in job_postings(page):
        offer = offer_from_posting(posting, source=source, url=url)
        if offer and (not it_only or looks_like_it(offer.title, *offer.technologies)):
            return offer
    return None


# --- portals (scrapers; offers private to the owner) ---


class ListingPortal(PortalSource):
    """Category listings (allowed by robots.txt), then offer pages with JSON-LD JobPosting."""

    listings: ClassVar[tuple[str, ...]]

    def offer_urls(self, listing: str) -> list[str]:
        raise NotImplementedError

    async def fetch(self, http: PoliteClient, known: Collection[str]) -> AsyncIterator[Item]:
        seen: set[str] = set()
        for listing_url in self.listings:
            listing = await http.get_text(listing_url)
            for url in self.offer_urls(listing):
                if url in seen:
                    continue
                seen.add(url)
                if url in known:
                    yield url
                    continue
                offer = await _offer_page(http, self.info.name, url)
                if offer is not None:
                    yield offer


class NoFluffJobs(ListingPortal):
    """Python offers only (the owner's profile), like the Just Join IT categories.

    The listing renders pages cumulatively: `?page=2` holds the first 40 offers (checked live
    on 2026-12-18), so one request covers two pages.
    """

    info = CATALOG["nofluffjobs"]
    base = "https://nofluffjobs.com"
    categories: ClassVar[tuple[str, ...]] = ("Python",)
    listings = tuple(f"https://nofluffjobs.com/pl/{c}?page=2" for c in categories)
    _job_link = re.compile(r'href="(/pl/job/[a-z0-9-]+)"')

    def offer_urls(self, listing: str) -> list[str]:
        return [self.base + path for path in self._job_link.findall(listing)]


class JustJoinIt(ListingPortal):
    """Category pages of justjoin.it; each embeds a schema.org ItemList with the offer URLs.

    The list sits in the Next.js payload, where quotes are escaped, so only the URL itself is
    matched. The sitemap is not used: since 2026-12-08 it redirects to public.justjoin.com,
    whose robots.txt answers 403 (checked live; listings verified on 2026-12-17).
    """

    info = CATALOG["justjoinit"]
    categories: ClassVar[tuple[str, ...]] = ("python", "data", "devops", "ai")
    listings = tuple(f"https://justjoin.it/job-offers/all-locations/{c}" for c in categories)
    _offer_url = re.compile(r"https://justjoin\.it/job-offer/[a-z0-9-]+")

    def offer_urls(self, listing: str) -> list[str]:
        return list(dict.fromkeys(self._offer_url.findall(listing)))  # unique, in list order


# --- official APIs (offers visible to everyone) ---


class Arbeitnow(BaseSource):
    """https://www.arbeitnow.com/api/job-board-api: paginated JSON, mostly Germany.

    Keeps IT offers in Poland; with `arbeitnow_remote_europe` also remote IT offers from the
    rest of Europe, labelled "Zdalnie (UE)" (unless they are open only outside Europe).
    """

    info = CATALOG["arbeitnow"]
    url = "https://www.arbeitnow.com/api/job-board-api"
    max_pages = 3
    remote_europe_label = "Zdalnie (UE)"
    europe_words = frozenset({"europe", "eu", "emea", "european", "europa"})
    elsewhere_words = frozenset(
        {"usa", "us", "canada", "latam", "apac", "asia", "india", "australia", "americas"}
    )

    def _remote_in_europe(self, job: dict[str, Any], location: str | None) -> bool:
        if not (self.settings.arbeitnow_remote_europe and job.get("remote") is True):
            return False
        words = set(re.findall(r"[a-z]+", fold(location or "")))
        return not (words & self.elsewhere_words) or bool(words & self.europe_words)

    async def fetch(self, http: PoliteClient, known: Collection[str]) -> AsyncIterator[Item]:
        for page in range(1, self.max_pages + 1):
            body = await http.get_json(self.url, {"page": str(page)})
            jobs = body.get("data", []) if isinstance(body, dict) else []
            for job in jobs:
                offer = self._offer(job)
                if offer is not None:
                    yield offer
            if not (isinstance(body, dict) and (body.get("links") or {}).get("next")):
                break

    def _offer(self, job: dict[str, Any]) -> FetchedOffer | None:
        title, company, url = (
            clean(job.get("title"), 200),
            clean(job.get("company_name"), 200),
            job.get("url"),
        )
        location = clean(job.get("location"), 200)
        if not (title and company and url) or not looks_like_it(title, *job.get("tags", [])):
            return None
        if not mentions_poland(location):
            if not self._remote_in_europe(job, location):
                return None
            place = location if location and "remote" not in fold(location) else None
            location = (
                f"{self.remote_europe_label} · {place}" if place else self.remote_europe_label
            )
        return FetchedOffer(
            source=self.info.name,
            url=str(url),
            title=title,
            company=company,
            description=html_to_text(job.get("description")) or title,
            work_mode=work_mode_from(bool(job.get("remote")), location, title),
            location=location,
            seniority=seniority_from(title, *job.get("job_types", [])),
            technologies=technologies_from(job.get("tags")),
            published_at=parse_date(job.get("created_at")),
        )


class Remotive(BaseSource):
    """https://remotive.com/api/remote-jobs: remote software jobs open to candidates in Poland.

    Remotive asks API users not to call it often: at most every 6 hours here. The public API
    ignores the `category` parameter (checked live on 2026-12-08: writing, sales and support jobs
    came back too), so the category of every job is checked here.
    """

    info = CATALOG["remotive"]
    url = "https://remotive.com/api/remote-jobs"
    min_interval = timedelta(hours=6)
    open_to = frozenset(
        {"poland", "polska", "europe", "emea", "worldwide", "anywhere", "cet", "eu"}
    )
    it_categories = frozenset(
        {
            "software development",
            "devops / sysadmin",
            "data and analytics",
            "data analysis",
            "qa",
            "information technology",
        }
    )

    async def fetch(self, http: PoliteClient, known: Collection[str]) -> AsyncIterator[Item]:
        body = await http.get_json(self.url, {"category": "software-dev", "limit": "100"})
        for job in body.get("jobs", []) if isinstance(body, dict) else []:
            offer = self._offer(job)
            if offer is not None:
                yield offer

    def _offer(self, job: dict[str, Any]) -> FetchedOffer | None:
        title, company, url = (
            clean(job.get("title"), 200),
            clean(job.get("company_name"), 200),
            job.get("url"),
        )
        where = set(
            re.findall(r"[a-z]+", str(job.get("candidate_required_location") or "").lower())
        )
        if not (title and company and url) or not where & self.open_to:
            return None
        if str(job.get("category") or "").strip().lower() not in self.it_categories:
            return None
        return FetchedOffer(
            source=self.info.name,
            url=str(url),
            title=title,
            company=company,
            description=html_to_text(job.get("description")) or title,
            work_mode=WorkMode.REMOTE,
            location=clean(job.get("candidate_required_location"), 200),
            seniority=seniority_from(title),
            technologies=technologies_from(job.get("tags")),
            published_at=parse_date(job.get("publication_date")),
        )


class Adzuna(BaseSource):
    """Adzuna Poland, IT category: https://api.adzuna.com/v1/api/jobs/pl/search/{page}."""

    info = CATALOG["adzuna"]
    url = "https://api.adzuna.com/v1/api/jobs/pl/search/{page}"
    max_pages = 2

    def __init__(self, settings: Settings) -> None:
        if not (settings.adzuna_app_id and settings.adzuna_app_key):
            raise SourceNotConfiguredError(
                "Adzuna: ustaw JOBRADAR_ADZUNA_APP_ID i JOBRADAR_ADZUNA_APP_KEY "
                "(bezpłatna rejestracja w developer.adzuna.com)."
            )
        super().__init__(settings)

    async def fetch(self, http: PoliteClient, known: Collection[str]) -> AsyncIterator[Item]:
        key = self.settings.adzuna_app_key
        assert key is not None and self.settings.adzuna_app_id is not None
        params = {
            "app_id": self.settings.adzuna_app_id,
            "app_key": key.get_secret_value(),
            "category": "it-jobs",
            "results_per_page": "50",
            "content-type": "application/json",
        }
        for page in range(1, self.max_pages + 1):
            body = await http.get_json(self.url.format(page=page), params)
            results = body.get("results", []) if isinstance(body, dict) else []
            for job in results:
                offer = self._offer(job)
                if offer is not None:
                    yield offer
            if len(results) < 50:
                break

    def _offer(self, job: dict[str, Any]) -> FetchedOffer | None:
        title = clean(job.get("title"), 200)
        company = clean((job.get("company") or {}).get("display_name"), 200)
        url = job.get("redirect_url")
        if not (title and company and url):
            return None
        location = clean((job.get("location") or {}).get("display_name"), 200)
        # Adzuna reports yearly salaries; small values are already monthly.
        low, high = job.get("salary_min"), job.get("salary_max")
        unit = "year" if (high or low or 0) > 60_000 else "month"
        salary_min, salary_max = salary_range(low, high, unit)
        return FetchedOffer(
            source=self.info.name,
            url=str(url),
            title=title,
            company=company,
            description=html_to_text(job.get("description")) or title,
            work_mode=work_mode_from(None, title, location, job.get("description")),
            location=location,
            seniority=seniority_from(title),
            salary_min=salary_min,
            salary_max=salary_max,
            salary_currency="PLN" if salary_min or salary_max else None,
            published_at=parse_date(job.get("created")),
        )
