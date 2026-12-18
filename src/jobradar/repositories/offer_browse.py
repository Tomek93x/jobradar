"""Browsing all active offers with filters (the "Wszystkie oferty" page)."""

import enum
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import ColumnElement, Select, String, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload, selectinload

from jobradar.models import PUBLIC_SOURCES, JobOffer, WorkMode
from jobradar.repositories.search import SearchHit, hybrid_search, text_query
from jobradar.services.fx import latest_rates_subquery, pln_amount
from jobradar.visibility import visible_offers

# Source filter value meaning "every source except the demo offers".
REAL_SOURCES = "real"


class OfferSort(enum.StrEnum):
    NEWEST = "newest"
    SALARY = "salary"  # highest top of the range first, in PLN


@dataclass(frozen=True)
class OfferFilters:
    source: str | None = None  # a source name, REAL_SOURCES, or None for everything
    technology: str | None = None  # case-insensitive, exact technology name
    seniority: str | None = None
    work_mode: WorkMode | None = None
    # Monthly PLN (foreign currencies converted at the NBP rate); top of the range at least this.
    salary_from: int | None = None
    added_within: timedelta | None = None  # added to JobRadar no longer ago than this


@dataclass(frozen=True)
class FilterOptions:
    sources: list[tuple[str, int]] = field(default_factory=list)
    technologies: list[tuple[str, int]] = field(default_factory=list)
    seniorities: list[str] = field(default_factory=list)


async def has_matchable_real_offers(session: AsyncSession, *, private: bool) -> bool:
    """Whether any active offer from a real job source already has its embedding (one EXISTS)."""
    query = select(
        select(JobOffer.id)
        .where(
            JobOffer.expired_at.is_(None),
            JobOffer.source.not_in(PUBLIC_SOURCES),
            JobOffer.embedding.is_not(None),
            visible_offers(private),
        )
        .exists()
    )
    return bool(await session.scalar(query))


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _filtered(
    query: Select[*tuple[Any, ...]],
    filters: OfferFilters,
    now: datetime,
    top_pln: ColumnElement[Any],
    private: bool,
) -> Select[*tuple[Any, ...]]:
    query = query.where(JobOffer.expired_at.is_(None), visible_offers(private))
    if filters.source == REAL_SOURCES:
        query = query.where(JobOffer.source.not_in(PUBLIC_SOURCES))
    elif filters.source:
        query = query.where(JobOffer.source == filters.source)
    if filters.technology:
        # technologies is a JSON array of strings: match one whole element, ignoring case.
        needle = f'%"{_escape_like(filters.technology.strip().lower())}"%'
        query = query.where(func.lower(cast(JobOffer.technologies, String)).like(needle, "\\"))
    if filters.seniority:
        query = query.where(JobOffer.seniority == filters.seniority)
    if filters.work_mode is not None:
        query = query.where(JobOffer.work_mode == filters.work_mode)
    if filters.salary_from is not None:
        query = query.where(top_pln >= filters.salary_from)
    if filters.added_within is not None:
        query = query.where(JobOffer.created_at >= now - filters.added_within)
    return query


def _top_pln_and_base(
    filters: OfferFilters, now: datetime, private: bool
) -> tuple[Any, Select[*tuple[Any, ...]]]:
    rates = latest_rates_subquery()
    top_pln = pln_amount(
        func.coalesce(JobOffer.salary_max, JobOffer.salary_min),
        JobOffer.salary_currency,
        rates.c.rate_pln,
    )
    joined = select(JobOffer).outerjoin(rates, rates.c.currency == JobOffer.salary_currency)
    return top_pln, _filtered(joined, filters, now, top_pln, private)


async def search_offers(
    session: AsyncSession,
    filters: OfferFilters,
    now: datetime,
    *,
    text: str,
    vector: list[float] | None,
    limit: int,
    offset: int = 0,
    private: bool,
) -> tuple[list[tuple[JobOffer, SearchHit]], int]:
    """Filtered offers ranked by hybrid search (full text + vector, RRF), best first.

    Without a query vector (embedding service down) it degrades to full-text search only.
    """
    _, base = _top_pln_and_base(filters, now, private)
    hits = await hybrid_search(session, base, tsquery=text_query(text), vector=vector)
    page = hits[offset : offset + limit]
    if not page:
        return [], len(hits)
    loaded = (
        await session.execute(
            select(JobOffer)
            .where(JobOffer.id.in_([h.offer_id for h in page]))
            .options(joinedload(JobOffer.company), selectinload(JobOffer.links))
        )
    ).scalars()
    by_id = {o.id: o for o in loaded}
    return [(by_id[h.offer_id], h) for h in page if h.offer_id in by_id], len(hits)


async def browse_offers(
    session: AsyncSession,
    filters: OfferFilters,
    now: datetime,
    *,
    limit: int,
    offset: int = 0,
    sort: OfferSort = OfferSort.NEWEST,
    private: bool,
) -> tuple[list[JobOffer], int]:
    """Active offers matching the filters, with company and portal links.

    Newest first by default; `OfferSort.SALARY` puts the best paid (in PLN) first and offers
    without a salary (or with a currency that has no NBP rate yet) last.
    """
    top_pln, base = _top_pln_and_base(filters, now, private)
    total = await session.scalar(select(func.count()).select_from(base.subquery())) or 0
    newest = (JobOffer.created_at.desc(), JobOffer.id.desc())
    order = (top_pln.desc().nulls_last(), *newest) if sort is OfferSort.SALARY else newest
    query = (
        base.options(joinedload(JobOffer.company), selectinload(JobOffer.links))
        .order_by(*order)
        .limit(limit)
        .offset(offset)
    )
    return list((await session.execute(query)).scalars()), int(total)


async def filter_options(
    session: AsyncSession, *, private: bool, top_technologies: int = 60
) -> FilterOptions:
    """Values present among the active offers the viewer may see, for the filter controls."""
    active = JobOffer.expired_at.is_(None) & visible_offers(private)
    sources = (
        await session.execute(
            select(JobOffer.source, func.count())
            .where(active)
            .group_by(JobOffer.source)
            .order_by(func.count().desc())
        )
    ).all()
    tech = func.jsonb_array_elements_text(JobOffer.technologies).label("tech")
    per_offer = select(tech).where(active).subquery()
    technologies = (
        await session.execute(
            select(per_offer.c.tech, func.count())
            .group_by(per_offer.c.tech)
            .order_by(func.count().desc(), per_offer.c.tech)
            .limit(top_technologies)
        )
    ).all()
    seniorities = (
        await session.execute(
            select(JobOffer.seniority)
            .where(active, JobOffer.seniority.is_not(None))
            .distinct()
            .order_by(JobOffer.seniority)
        )
    ).scalars()
    return FilterOptions(
        sources=[(name, n) for name, n in sources],
        technologies=[(name, n) for name, n in technologies],
        seniorities=[s for s in seniorities if s],
    )
