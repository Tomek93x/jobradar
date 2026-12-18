"""Which sources exist, which are enabled in JOBRADAR_FETCH_SOURCES, and which can run."""

from dataclasses import dataclass

from jobradar.config import Settings
from jobradar.sources.adapters import Adzuna, Arbeitnow, JustJoinIt, NoFluffJobs, Remotive
from jobradar.sources.base import BaseSource, SourceUnavailableError
from jobradar.sources.catalog import CATALOG, SourceInfo

ADAPTERS: dict[str, type[BaseSource]] = {
    adapter.info.name: adapter for adapter in (NoFluffJobs, JustJoinIt, Arbeitnow, Remotive, Adzuna)
}


class UnknownSourceError(ValueError):
    pass


@dataclass(frozen=True)
class SourceStatus:
    info: SourceInfo
    enabled: bool  # listed in JOBRADAR_FETCH_SOURCES
    available: bool  # can run here and now (adapter, keys, contact)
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
    return ADAPTERS[name](settings)


def statuses(settings: Settings) -> list[SourceStatus]:
    enabled = set(enabled_names(settings))
    result = []
    for name, info in CATALOG.items():
        try:
            create_source(name, settings)
        except SourceUnavailableError as exc:
            result.append(SourceStatus(info, name in enabled, False, str(exc)))
        else:
            result.append(SourceStatus(info, name in enabled, True, None))
    return result
