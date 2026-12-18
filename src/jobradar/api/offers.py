from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from jobradar.auth import get_optional_user, require_admin
from jobradar.config import Settings, get_settings
from jobradar.db.session import get_session
from jobradar.embeddings.indexing import OFFER_TEXT_FIELDS
from jobradar.models import JobOffer, User, WorkMode
from jobradar.queue import EMBED_OFFERS, JobQueue, get_job_queue
from jobradar.repositories import offers as repo
from jobradar.schemas.offer import (
    OfferCreate,
    OfferPage,
    OfferRead,
    OfferUpdate,
    check_salary_range,
)
from jobradar.visibility import sees_private_offers

router = APIRouter(prefix="/offers", tags=["offers"])

SessionDep = Annotated[AsyncSession, Depends(get_session)]
QueueDep = Annotated[JobQueue, Depends(get_job_queue)]
# Writes to shared offer data need the admin token; the demo session is read-only.
ADMIN_ONLY = [Depends(require_admin)]


async def private_offers(
    user: Annotated[User | None, Depends(get_optional_user)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> bool:
    """Offers scraped from portals are listed only for the owner's session."""
    return sees_private_offers(user, settings)


PrivateDep = Annotated[bool, Depends(private_offers)]


async def _get_or_404(session: AsyncSession, offer_id: int, *, private: bool) -> JobOffer:
    offer = await repo.get_offer(session, offer_id, private=private)
    if offer is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Offer not found")
    return offer


async def _ensure_source_url_free(
    session: AsyncSession, source_url: str | None, exclude_offer_id: int | None = None
) -> None:
    if source_url is not None and await repo.source_url_taken(
        session, source_url, exclude_offer_id=exclude_offer_id
    ):
        raise HTTPException(
            status.HTTP_409_CONFLICT, detail="An offer with this source_url already exists"
        )


@router.get("", response_model=OfferPage)
async def list_offers(
    session: SessionDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    company_id: int | None = None,
    work_mode: WorkMode | None = None,
    *,
    private: PrivateDep,
) -> OfferPage:
    items, total = await repo.list_offers(
        session,
        limit=limit,
        offset=offset,
        company_id=company_id,
        work_mode=work_mode,
        private=private,
    )
    return OfferPage(
        items=[OfferRead.model_validate(o) for o in items], total=total, limit=limit, offset=offset
    )


@router.get("/{offer_id}", response_model=OfferRead)
async def get_offer(offer_id: int, session: SessionDep, private: PrivateDep) -> JobOffer:
    return await _get_or_404(session, offer_id, private=private)


@router.post(
    "", response_model=OfferRead, status_code=status.HTTP_201_CREATED, dependencies=ADMIN_ONLY
)
async def create_offer(payload: OfferCreate, session: SessionDep, queue: QueueDep) -> JobOffer:
    if not await repo.company_exists(session, payload.company_id):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Company {payload.company_id} does not exist",
        )
    data = payload.model_dump(mode="json")
    data["published_at"] = payload.published_at  # keep datetime, not its JSON string
    await _ensure_source_url_free(session, data["source_url"])
    offer = await repo.create_offer(session, data)
    await queue.enqueue(EMBED_OFFERS, [offer.id])
    return offer


@router.patch("/{offer_id}", response_model=OfferRead, dependencies=ADMIN_ONLY)
async def update_offer(
    offer_id: int, payload: OfferUpdate, session: SessionDep, queue: QueueDep
) -> JobOffer:
    offer = await _get_or_404(session, offer_id, private=True)  # admin token
    changes = payload.model_dump(mode="json", exclude_unset=True)
    if "published_at" in changes:
        changes["published_at"] = payload.published_at

    try:
        check_salary_range(
            changes.get("salary_min", offer.salary_min),
            changes.get("salary_max", offer.salary_max),
        )
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc

    await _ensure_source_url_free(session, changes.get("source_url"), exclude_offer_id=offer.id)
    text_changed = any(
        field in OFFER_TEXT_FIELDS and getattr(offer, field) != value
        for field, value in changes.items()
    )
    if text_changed:
        changes["embedding"] = None  # stale; recomputed by the background job
    updated = await repo.update_offer(session, offer, changes)
    if text_changed:
        await queue.enqueue(EMBED_OFFERS, [updated.id])
    return updated


@router.delete("/{offer_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=ADMIN_ONLY)
async def delete_offer(offer_id: int, session: SessionDep) -> Response:
    offer = await _get_or_404(session, offer_id, private=True)  # admin token
    await repo.delete_offer(session, offer)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
