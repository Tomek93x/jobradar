"""Every known job source with its type and availability (see docs/sources.md)."""

from dataclasses import dataclass
from enum import StrEnum


class SourceKind(StrEnum):
    PORTAL = "portal"  # web pages: scraper; its offers are private to the owner
    API = "api"  # official API: offers visible to everyone


@dataclass(frozen=True)
class SourceInfo:
    name: str
    label: str
    kind: SourceKind
    homepage: str
    # None if an adapter exists; otherwise why the source cannot be used.
    unavailable_reason: str | None = None
    # Not verified against the live site yet: off unless enabled explicitly in .env.
    experimental: bool = False


CLOUDFLARE = (
    "Portal odpowiada 403 i wyzwaniem Cloudflare na zapytania uczciwego klienta; dostęp "
    "wymagałby obejścia zabezpieczeń, czego nie robimy."
)

CATALOG: dict[str, SourceInfo] = {
    info.name: info
    for info in (
        SourceInfo("nofluffjobs", "No Fluff Jobs", SourceKind.PORTAL, "https://nofluffjobs.com"),
        SourceInfo("justjoinit", "Just Join IT", SourceKind.PORTAL, "https://justjoin.it"),
        SourceInfo(
            "rocketjobs",
            "RocketJobs",
            SourceKind.PORTAL,
            "https://rocketjobs.pl",
            "Kategoria IT RocketJobs przekierowuje na Just Join IT (ten sam właściciel), więc "
            "te oferty pobiera adapter Just Join IT; reszta portalu to oferty spoza IT.",
        ),
        SourceInfo("pracuj", "Pracuj.pl", SourceKind.PORTAL, "https://www.pracuj.pl", CLOUDFLARE),
        SourceInfo(
            "theprotocol", "theprotocol.it", SourceKind.PORTAL, "https://theprotocol.it", CLOUDFLARE
        ),
        SourceInfo(
            "bulldogjob", "Bulldogjob", SourceKind.PORTAL, "https://bulldogjob.pl", CLOUDFLARE
        ),
        SourceInfo("arbeitnow", "Arbeitnow", SourceKind.API, "https://www.arbeitnow.com"),
        SourceInfo("remotive", "Remotive", SourceKind.API, "https://remotive.com"),
        SourceInfo("adzuna", "Adzuna", SourceKind.API, "https://www.adzuna.pl"),
    )
}


def source_label(name: str) -> str:
    """Human name of a source; the demo offers (seed / manual) are labelled as such."""
    if name in ("manual", "seed"):
        return "oferta demo"
    info = CATALOG.get(name)
    return info.label if info else name
