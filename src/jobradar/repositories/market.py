"""Market statistics: salary quartiles per level, technology, city and work mode; trends.

Salaries are monthly amounts in PLN (foreign currencies at the newest NBP rate), taken as the
middle of the range (or the single bound when only one is known). Every function is one SQL
query with aggregates (percentile_cont) and, where useful, window functions; the page runs a
fixed number of queries whatever the data (no N+1).
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import ColumnElement, Select, Subquery, func, select, true
from sqlalchemy.ext.asyncio import AsyncSession

from jobradar.models import PUBLIC_SOURCES, JobOffer
from jobradar.services.fx import latest_rates_subquery, pln_amount
from jobradar.visibility import visible_offers

MIN_GROUP_SIZE = 3  # quartiles of fewer offers say nothing


@dataclass(frozen=True)
class SalaryStats:
    group: str
    offers: int
    q1: int
    median: int
    q3: int


@dataclass(frozen=True)
class WeekStats:
    week: datetime
    offers: int  # all offers added that week
    salaried: int  # of which with a salary
    median: int | None
    median_4w: int | None  # moving average of the weekly medians, current + 3 previous weeks
    change: int | None  # offers vs the previous week


@dataclass(frozen=True)
class MarketScope:
    since: datetime
    real_only: bool
    private: bool  # include offers scraped from portals (the owner only)


def _scoped(query: Select[*tuple[Any, ...]], scope: MarketScope) -> Select[*tuple[Any, ...]]:
    query = query.where(JobOffer.created_at >= scope.since, visible_offers(scope.private))
    if scope.real_only:
        query = query.where(JobOffer.source.not_in(PUBLIC_SOURCES))
    return query


def salaried_offers(scope: MarketScope) -> Subquery:
    """Offers in scope with `salary_pln`: the monthly mid-range in PLN."""
    rates = latest_rates_subquery()
    low = func.coalesce(JobOffer.salary_min, JobOffer.salary_max)
    high = func.coalesce(JobOffer.salary_max, JobOffer.salary_min)
    salary = pln_amount((low + high) / 2.0, JobOffer.salary_currency, rates.c.rate_pln)
    query = (
        select(
            JobOffer.id,
            JobOffer.seniority,
            JobOffer.work_mode,
            JobOffer.location,
            JobOffer.skills,
            salary.label("salary_pln"),
        )
        .outerjoin(rates, rates.c.currency == JobOffer.salary_currency)
        .where(low.is_not(None))
    )
    salaried = _scoped(query, scope).subquery("salaried")
    # A currency without any NBP rate yet gives NULL: such offers are left out.
    return select(salaried).where(salaried.c.salary_pln.is_not(None)).subquery("salaried_pln")


def _quartiles(value: ColumnElement[Any]) -> list[ColumnElement[Any]]:
    return [
        func.count().label("offers"),
        func.percentile_cont(0.25).within_group(value).label("q1"),
        func.percentile_cont(0.5).within_group(value).label("median"),
        func.percentile_cont(0.75).within_group(value).label("q3"),
    ]


def _stats(rows: Any) -> list[SalaryStats]:
    return [
        SalaryStats(str(r.group), r.offers, round(r.q1), round(r.median), round(r.q3)) for r in rows
    ]


async def salary_by_column(
    session: AsyncSession, scope: MarketScope, column: str
) -> list[SalaryStats]:
    """Quartiles per value of `seniority` or `work_mode` (groups with enough offers)."""
    salaried = salaried_offers(scope)
    group = salaried.c[column]
    median = func.percentile_cont(0.5).within_group(salaried.c.salary_pln)
    rows = await session.execute(
        select(group.label("group"), *_quartiles(salaried.c.salary_pln))
        .where(group.is_not(None))
        .group_by(group)
        .having(func.count() >= MIN_GROUP_SIZE)
        .order_by(median.desc())
    )
    return _stats(rows)


async def salary_by_city(
    session: AsyncSession, scope: MarketScope, limit: int = 10
) -> list[SalaryStats]:
    """Quartiles per city: the first part of the location ("Warszawa, Mokotów" -> Warszawa)."""
    salaried = salaried_offers(scope)
    city = func.initcap(func.trim(func.split_part(salaried.c.location, ",", 1)))
    rows = await session.execute(
        select(city.label("group"), *_quartiles(salaried.c.salary_pln))
        .where(salaried.c.location.is_not(None), city != "", city.not_ilike("%remote%"))
        .group_by(city)
        .having(func.count() >= MIN_GROUP_SIZE)
        .order_by(func.count().desc(), city)
        .limit(limit)
    )
    return _stats(rows)


async def salary_by_technology(
    session: AsyncSession, scope: MarketScope, limit: int = 12
) -> list[SalaryStats]:
    """Quartiles for the `limit` most frequent technologies among salaried offers.

    The technologies are ranked with a window function (rank() over the offer count), so
    one query both picks the top ones and computes their quartiles.
    """
    salaried = salaried_offers(scope)
    tech = func.jsonb_array_elements_text(salaried.c.skills).table_valued("value").render_derived()
    per_tech = (
        select(tech.c.value.label("group"), *_quartiles(salaried.c.salary_pln))
        .select_from(salaried)
        .join(tech, true())
        .where(salaried.c.skills.is_not(None))
        .group_by(tech.c.value)
        .having(func.count() >= MIN_GROUP_SIZE)
    ).subquery("per_tech")
    ranked = select(
        per_tech,
        func.rank().over(order_by=(per_tech.c.offers.desc(), per_tech.c.group)).label("rank"),
    ).subquery("ranked")
    rows = await session.execute(
        select(ranked).where(ranked.c.rank <= limit).order_by(ranked.c.median.desc())
    )
    return _stats(rows)


async def weekly_trend(session: AsyncSession, scope: MarketScope) -> list[WeekStats]:
    """Offers and median salary per week, with a 4-week moving average and week-on-week change."""
    rates = latest_rates_subquery()
    low = func.coalesce(JobOffer.salary_min, JobOffer.salary_max)
    high = func.coalesce(JobOffer.salary_max, JobOffer.salary_min)
    salary = pln_amount((low + high) / 2.0, JobOffer.salary_currency, rates.c.rate_pln)
    week = func.date_trunc("week", JobOffer.created_at)
    weekly = _scoped(
        select(
            week.label("week"),
            func.count().label("offers"),
            func.count(salary).label("salaried"),
            func.percentile_cont(0.5).within_group(salary).label("median"),
        )
        .outerjoin(rates, rates.c.currency == JobOffer.salary_currency)
        .group_by(week),
        scope,
    ).subquery("weekly")
    by_week = weekly.c.week
    rows = await session.execute(
        select(
            weekly,
            func.avg(weekly.c.median).over(order_by=by_week, rows=(-3, 0)).label("median_4w"),
            (weekly.c.offers - func.lag(weekly.c.offers).over(order_by=by_week)).label("change"),
        ).order_by(by_week)
    )
    return [
        WeekStats(
            week=r.week,
            offers=r.offers,
            salaried=r.salaried,
            median=round(r.median) if r.median is not None else None,
            median_4w=round(r.median_4w) if r.median_4w is not None else None,
            change=r.change,
        )
        for r in rows
    ]


@dataclass(frozen=True)
class MarketSummary:
    offers: int
    salaried: int
    median: int | None


async def market_summary(session: AsyncSession, scope: MarketScope) -> MarketSummary:
    salaried = salaried_offers(scope)
    total = _scoped(select(func.count()).select_from(JobOffer), scope).scalar_subquery()
    row = (
        await session.execute(
            select(
                total,
                func.count(),
                func.percentile_cont(0.5).within_group(salaried.c.salary_pln),
            ).select_from(salaried)
        )
    ).one()
    return MarketSummary(row[0], row[1], round(row[2]) if row[2] is not None else None)


def scope_for(now: datetime, days: int, real_only: bool, *, private: bool) -> MarketScope:
    return MarketScope(since=now - timedelta(days=days), real_only=real_only, private=private)
