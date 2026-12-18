"""Database access for job offers. No HTTP concerns: the API layer maps results to responses."""

from collections.abc import Sequence
from typing import Any

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from jobradar.models import Company, JobOffer, WorkMode
from jobradar.visibility import visible_offers


def _filtered(
    query: Select[*tuple[Any, ...]],
    company_id: int | None,
    work_mode: WorkMode | None,
    private: bool,
) -> Select[*tuple[Any, ...]]:
    query = query.where(visible_offers(private))
    if company_id is not None:
        query = query.where(JobOffer.company_id == company_id)
    if work_mode is not None:
        query = query.where(JobOffer.work_mode == work_mode)
    return query


async def get_offer(session: AsyncSession, offer_id: int, *, private: bool) -> JobOffer | None:
    """The offer, or None if it does not exist or is private to the owner (`private` off)."""
    query = (
        select(JobOffer)
        .options(selectinload(JobOffer.company))
        .where(JobOffer.id == offer_id, visible_offers(private))
        # Refresh server-side values (e.g. updated_at) even if the object is already loaded.
        .execution_options(populate_existing=True)
    )
    return (await session.execute(query)).scalar_one_or_none()


async def list_offers(
    session: AsyncSession,
    *,
    limit: int,
    offset: int,
    company_id: int | None = None,
    work_mode: WorkMode | None = None,
    private: bool,
) -> tuple[Sequence[JobOffer], int]:
    total_query = _filtered(select(func.count(JobOffer.id)), company_id, work_mode, private)
    total = (await session.execute(total_query)).scalar_one()

    items_query = _filtered(
        select(JobOffer).options(selectinload(JobOffer.company)), company_id, work_mode, private
    )
    items_query = (
        items_query.order_by(JobOffer.published_at.desc().nulls_last(), JobOffer.id.desc())
        .limit(limit)
        .offset(offset)
    )
    items = (await session.execute(items_query)).scalars().all()
    return items, total


async def company_exists(session: AsyncSession, company_id: int) -> bool:
    return await session.get(Company, company_id) is not None


async def source_url_taken(
    session: AsyncSession, source_url: str, *, exclude_offer_id: int | None = None
) -> bool:
    query = select(JobOffer.id).where(JobOffer.source_url == source_url)
    if exclude_offer_id is not None:
        query = query.where(JobOffer.id != exclude_offer_id)
    return (await session.execute(query.limit(1))).first() is not None


async def create_offer(session: AsyncSession, data: dict[str, Any]) -> JobOffer:
    offer = JobOffer(**data)
    session.add(offer)
    await session.commit()
    created = await get_offer(session, offer.id, private=True)
    assert created is not None
    return created


async def update_offer(session: AsyncSession, offer: JobOffer, changes: dict[str, Any]) -> JobOffer:
    for field, value in changes.items():
        setattr(offer, field, value)
    if changes.keys() & {"title", "description", "technologies"}:
        offer.skills = None  # re-extracted by the worker
    await session.commit()
    updated = await get_offer(session, offer.id, private=True)
    assert updated is not None
    return updated


async def delete_offer(session: AsyncSession, offer: JobOffer) -> None:
    await session.delete(offer)
    await session.commit()
