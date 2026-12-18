"""Manual relevance labels of CV-offer pairs ("Ocena trafności"): input of `jobradar eval`."""

from typing import Annotated

from fastapi import APIRouter, Form, HTTPException, Request, status
from fastapi.responses import HTMLResponse
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from jobradar.auth import get_owned_cv
from jobradar.config import Settings
from jobradar.models import CV, PUBLIC_SOURCES, JobOffer, Relevance, RelevanceLabel, User
from jobradar.repositories.matching import top_offers_for_cv
from jobradar.repositories.search import any_terms_query, hybrid_search
from jobradar.skills.extraction import cv_skills
from jobradar.visibility import sees_private_offers, visible_offers
from jobradar.web.routes import (
    OfferScope,
    OptionalUserDep,
    SessionDep,
    SettingsDep,
    default_offer_scope,
    fragment,
    load_pair,
    page_user,
    render,
    scope_context,
)

router = APIRouter(include_in_schema=False)

POOL_PER_METHOD = 15  # top offers of each ranking shown for labelling

RELEVANCE_LABELS = {
    Relevance.YES: "pasuje",
    Relevance.PARTIAL: "częściowo",
    Relevance.NO: "nie pasuje",
}


def can_label(user: User, settings: Settings) -> bool:
    """The demo account is shared by every visitor of the public demo: read-only there."""
    return settings.environment == "local" or not user.is_demo


async def labelling_pool(
    session: AsyncSession, cv: CV, *, real_only: bool, private: bool
) -> list[JobOffer]:
    """The best offers of both rankings plus the ones labelled before, in a neutral order.

    Ordered by id, not by rank, and without similarity scores: the labeller should judge the
    offer, not the method that found it.
    """
    ids = {
        o.id
        for o, _ in await top_offers_for_cv(
            session, cv.id, POOL_PER_METHOD, real_only=real_only, private=private
        )
    }
    candidates = select(JobOffer).where(JobOffer.expired_at.is_(None), visible_offers(private))
    if real_only:
        candidates = candidates.where(JobOffer.source.not_in(PUBLIC_SOURCES))
    vector = [float(x) for x in cv.embedding] if cv.embedding is not None else None
    hits = await hybrid_search(
        session,
        candidates,
        tsquery=any_terms_query(sorted(cv_skills(cv.content))),
        vector=vector,
        limit=POOL_PER_METHOD,
    )
    ids |= {h.offer_id for h in hits}
    labelled = select(RelevanceLabel.offer_id).where(RelevanceLabel.cv_id == cv.id)
    query = (
        select(JobOffer)
        .options(joinedload(JobOffer.company))
        .where(JobOffer.id.in_(ids) | JobOffer.id.in_(labelled), visible_offers(private))
        .order_by(JobOffer.id)
    )
    if real_only:
        query = query.where(JobOffer.source.not_in(PUBLIC_SOURCES))
    return list((await session.execute(query)).scalars())


@router.get("/app/cvs/{cv_id}/labels", name="cv_labels", response_class=HTMLResponse)
async def labels_page(
    request: Request,
    cv_id: int,
    user: OptionalUserDep,
    session: SessionDep,
    settings: SettingsDep,
    offers: OfferScope | None = None,
) -> HTMLResponse:
    current = page_user(user)
    cv = await get_owned_cv(session, current, cv_id)
    scope = offers if offers is not None else default_offer_scope(settings)
    pool = [] if cv.embedding is None else await labelling_pool(
        session, cv, real_only=scope is OfferScope.REAL,
        private=sees_private_offers(current, settings),
    )  # fmt: skip
    rows = await session.execute(
        select(RelevanceLabel.offer_id, RelevanceLabel.label).where(RelevanceLabel.cv_id == cv.id)
    )
    labels = {offer_id: Relevance(label) for offer_id, label in rows}
    return render(
        request,
        "labels.html",
        current,
        cv=cv,
        scope=scope,
        **await scope_context(session, settings, scope, current),
        pool=pool,
        labels=labels,
        labelled=sum(1 for o in pool if o.id in labels),
        editable=can_label(current, settings),
        choices=RELEVANCE_LABELS,
    )


@router.post("/app/cvs/{cv_id}/labels/{offer_id}", name="set_label", response_class=HTMLResponse)
async def set_label(
    request: Request,
    cv_id: int,
    offer_id: int,
    label: Annotated[str, Form()],
    user: OptionalUserDep,
    session: SessionDep,
    settings: SettingsDep,
) -> HTMLResponse:
    """Store (or with an empty value: remove) the label; returns the updated row."""
    current = page_user(user)
    if not can_label(current, settings):
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="Demo account is read-only")
    cv, offer = await load_pair(session, current, cv_id, offer_id, settings)
    if label == "":
        await session.execute(
            delete(RelevanceLabel).where(
                RelevanceLabel.cv_id == cv.id, RelevanceLabel.offer_id == offer.id
            )
        )
        value = None
    else:
        try:
            value = Relevance(int(label))
        except ValueError as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Bad label") from exc
        await session.execute(
            insert(RelevanceLabel)
            .values(cv_id=cv.id, offer_id=offer.id, label=int(value))
            .on_conflict_do_update(
                index_elements=["cv_id", "offer_id"],
                set_={"label": int(value), "labelled_at": func.now()},
            )
        )
    await session.commit()
    return fragment(
        request,
        "_label_row.html",
        cv=cv,
        offer=offer,
        current=value,
        editable=True,
        choices=RELEVANCE_LABELS,
    )
