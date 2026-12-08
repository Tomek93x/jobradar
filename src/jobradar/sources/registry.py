"""Which sources exist, which are enabled in .env, and which can run in this environment."""

from dataclasses import dataclass

from jobradar.config import Settings
from jobradar.sources.adapters import (
    Adzuna,
    Arbeitnow,
    JustJoinIt,
    NoFluffJobs,
    Remotive,
    RocketJobs,
)
from jobradar.sources.base import BaseSource, ScrapingNotAllowedError, SourceUnavailableError
from jobradar.sources.catalog import CATALOG, SourceInfo, SourceKind

ADAPTERS: dict[str, type[BaseSource]] = {
    adapter.info.name: adapter
    for adapter in (NoFluffJobs, JustJoinIt, RocketJobs, Arbeitnow, Remotive, Adzuna)
}


class UnknownSourceError(ValueError):
    pass


@dataclass(frozen=True)
class SourceStatus:
    info: SourceInfo
    enabled: bool  # listed in JOBRADAR_FETCH_SOURCES
    available: bool  # can run here and now (adapter, environment, keys)
    reason: str | None  # why not, if not available


def enabled_names(settings: Settings) -> list[str]:
    names = [n.strip().lower() for n in settings.fetch_sources.split(",") if n.strip()]
    return [n for n in names if n in CATALOG]


def create_source(name: str, settings: Settings) -> BaseSource:
    """An adapter ready to run; raises if the source is unknown or cannot run here."""
    if name not in CATALOG:
        raise UnknownSourceError(f"Nieznane źródło: {name}. Dostępne: {', '.join(CATALOG)}")
    info = CATALOG[name]
    if info.unavailable_reason:
        raise SourceUnavailableError(f"{info.label}: {info.unavailable_reason}")
    if info.kind is SourceKind.PORTAL and settings.environment != "local":
        raise ScrapingNotAllowedError(
            f"{info.label}: scrapery portali działają tylko przy JOBRADAR_ENVIRONMENT=local."
        )
    return ADAPTERS[name](settings)


def statuses(settings: Settings) -> list[SourceStatus]:
    enabled = set(enabled_names(settings))
    result = []
    for name, info in CATALOG.items():
        try:
            create_source(name, settings)
        except (SourceUnavailableError, ScrapingNotAllowedError) as exc:
            result.append(SourceStatus(info, name in enabled, False, str(exc)))
        else:
            result.append(SourceStatus(info, name in enabled, True, None))
    return result
