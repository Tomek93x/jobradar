"""Who sees which offers: offers scraped from job portals are private to the project owner.

Offers from official APIs (Arbeitnow, Adzuna, ...) and the demo offers are visible to everyone.
Offers whose source is a portal scraper (No Fluff Jobs, Just Join IT) are shown and matched
only for the owner (a user with `is_owner`, logged in with the admin token), and for anyone on
the owner's own machine (`JOBRADAR_ENVIRONMENT=local`).

Every query that returns offers takes a `private` flag and adds `visible_offers(private)`.
"""

from sqlalchemy import ColumnElement, true

from jobradar.config import Settings
from jobradar.models import JobOffer, User
from jobradar.sources.catalog import CATALOG, SourceKind

PRIVATE_SOURCES = frozenset(
    name for name, info in CATALOG.items() if info.kind is SourceKind.PORTAL
)


def sees_private_offers(user: User | None, settings: Settings) -> bool:
    return settings.environment == "local" or (user is not None and user.is_owner)


def visible_offers(private: bool) -> ColumnElement[bool]:
    """WHERE clause: every offer for the owner, offers from public sources for anyone else."""
    return true() if private else JobOffer.source.not_in(PRIVATE_SOURCES)


def is_visible(source: str, private: bool) -> bool:
    return private or source not in PRIVATE_SOURCES
