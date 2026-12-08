"""Numbers for the job sources panel: per-source offers, recent totals and run history."""

from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from jobradar.models import FetchRun, JobOffer, OfferLink


@dataclass(frozen=True)
class SourceTotals:
    active_offers: int = 0
    expired_offers: int = 0
    links: int = 0
    runs: int = 0
    created: int = 0
    updated: int = 0
    linked: int = 0
    errors: int = 0
    last_run: FetchRun | None = None
    disabled_until: datetime | None = None


async def source_totals(
    session: AsyncSession, now: datetime, window: timedelta = timedelta(days=7)
) -> dict[str, SourceTotals]:
    offers = {
        row.source: row
        for row in await session.execute(
            select(
                JobOffer.source,
                func.count().filter(JobOffer.expired_at.is_(None)).label("active"),
                func.count().filter(JobOffer.expired_at.is_not(None)).label("expired"),
            ).group_by(JobOffer.source)
        )
    }
    link_rows = await session.execute(
        select(OfferLink.source, func.count()).group_by(OfferLink.source)
    )
    links: dict[str, int] = {source: n for source, n in link_rows.all()}
    runs = {
        row.source: row
        for row in await session.execute(
            select(
                FetchRun.source,
                func.count().filter(FetchRun.status != "skipped").label("runs"),
                func.coalesce(func.sum(FetchRun.created), 0).label("created"),
                func.coalesce(func.sum(FetchRun.updated), 0).label("updated"),
                func.coalesce(func.sum(FetchRun.linked), 0).label("linked"),
                func.coalesce(func.sum(FetchRun.errors), 0).label("errors"),
            )
            .where(FetchRun.started_at > now - window)
            .group_by(FetchRun.source)
        )
    }
    disabled_rows = await session.execute(
        select(FetchRun.source, func.max(FetchRun.disabled_until))
        .where(FetchRun.disabled_until > now)
        .group_by(FetchRun.source)
    )
    disabled: dict[str, datetime] = {
        source: until for source, until in disabled_rows.all() if until is not None
    }
    latest_ids = select(func.max(FetchRun.id)).group_by(FetchRun.source).scalar_subquery()
    last_runs = {
        run.source: run
        for run in (
            await session.execute(select(FetchRun).where(FetchRun.id.in_(latest_ids)))
        ).scalars()
    }
    names = set(offers) | set(links) | set(runs) | set(last_runs)
    return {
        name: SourceTotals(
            active_offers=offers[name].active if name in offers else 0,
            expired_offers=offers[name].expired if name in offers else 0,
            links=links.get(name, 0),
            runs=runs[name].runs if name in runs else 0,
            created=runs[name].created if name in runs else 0,
            updated=runs[name].updated if name in runs else 0,
            linked=runs[name].linked if name in runs else 0,
            errors=runs[name].errors if name in runs else 0,
            last_run=last_runs.get(name),
            disabled_until=disabled.get(name),
        )
        for name in names
    }


async def recent_runs(session: AsyncSession, limit: int = 30) -> list[FetchRun]:
    query = select(FetchRun).order_by(FetchRun.started_at.desc(), FetchRun.id.desc()).limit(limit)
    return list((await session.execute(query)).scalars())


async def duplicate_offers(session: AsyncSession) -> int:
    """Offers published on more than one portal (one record, several links)."""
    per_offer = (
        select(OfferLink.offer_id)
        .group_by(OfferLink.offer_id)
        .having(func.count(func.distinct(OfferLink.source)) > 1)
        .subquery()
    )
    return int(await session.scalar(select(func.count()).select_from(per_offer)) or 0)
