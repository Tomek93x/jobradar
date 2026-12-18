"""The JobSource interface and the normalised offer every adapter produces."""

from collections.abc import AsyncIterator, Collection
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import ClassVar, Protocol

from jobradar.config import Settings
from jobradar.models import WorkMode
from jobradar.sources.catalog import CATALOG, SourceInfo, SourceKind
from jobradar.sources.http import PoliteClient


@dataclass
class FetchedOffer:
    """Only the basic facts of an offer, plus the description (for embeddings only, never shown)."""

    source: str
    url: str
    title: str
    company: str
    description: str  # never shown publicly
    work_mode: WorkMode
    location: str | None = None
    seniority: str | None = None
    salary_min: int | None = None
    salary_max: int | None = None
    salary_currency: str | None = None
    technologies: list[str] = field(default_factory=list)
    published_at: datetime | None = None
    valid_through: datetime | None = None


class SourceUnavailableError(RuntimeError):
    """The source cannot run (no adapter, missing API key or contact); the message says why."""


class SourceNotConfiguredError(SourceUnavailableError):
    """The source needs credentials that are not set yet (e.g. API keys)."""


class JobSource(Protocol):
    info: ClassVar[SourceInfo]
    # Polite minimum time between two runs of this source.
    min_interval: ClassVar[timedelta]

    def client(self) -> PoliteClient: ...

    def fetch(
        self, http: PoliteClient, known: Collection[str]
    ) -> AsyncIterator[FetchedOffer | str]:
        """Yield offers until done (stops early when `http` runs out of its request budget).

        For URLs in `known` (offers already stored) an adapter may yield just the URL instead
        of fetching the page again: it marks the offer as still listed.
        """
        ...


# Portals are scraped at most this often (the hourly job passes them over in between).
PORTAL_INTERVAL = timedelta(hours=6)


class BaseSource:
    info: ClassVar[SourceInfo]
    min_interval: ClassVar[timedelta] = timedelta(minutes=55)
    check_robots: ClassVar[bool] = False

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def fetch(
        self, http: PoliteClient, known: Collection[str]
    ) -> AsyncIterator[FetchedOffer | str]:
        raise NotImplementedError

    def client(self) -> PoliteClient:
        return PoliteClient(
            self.info.name,
            contact=self.settings.fetch_contact,
            delay_seconds=self.settings.fetch_delay_seconds,
            max_requests=self.settings.fetch_max_requests,
            check_robots=self.check_robots,
            retries=self.settings.fetch_retries,
            backoff_seconds=self.settings.fetch_backoff_seconds,
        )


class PortalSource(BaseSource):
    """Scraper of a job portal's public pages, robots.txt always checked.

    Runs wherever it is listed in JOBRADAR_FETCH_SOURCES, at most every PORTAL_INTERVAL; the
    offers it brings are private to the owner (see jobradar.visibility).
    """

    check_robots = True
    min_interval = PORTAL_INTERVAL

    def __init__(self, settings: Settings) -> None:
        if not settings.fetch_contact:
            raise SourceUnavailableError(
                f"{self.info.label}: ustaw JOBRADAR_FETCH_CONTACT (kontakt w User-Agent)."
            )
        super().__init__(settings)


def info(name: str) -> SourceInfo:
    return CATALOG[name]


def is_portal(name: str) -> bool:
    return CATALOG[name].kind is SourceKind.PORTAL
