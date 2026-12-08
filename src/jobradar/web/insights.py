"""Insight pages: "Braki w CV" (technology gaps) and "Rynek" (market statistics)."""

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

from jobradar.auth import get_owned_cv
from jobradar.repositories.insights import cv_gaps
from jobradar.web.routes import (
    OfferScope,
    OptionalUserDep,
    SessionDep,
    SettingsDep,
    default_offer_scope,
    page_user,
    render,
)

router = APIRouter(include_in_schema=False)

GAP_TOP_OFFERS = 50  # best-matching offers analysed for gaps


@router.get("/app/cvs/{cv_id}/gaps", name="cv_gaps", response_class=HTMLResponse)
async def gaps_page(
    request: Request,
    cv_id: int,
    user: OptionalUserDep,
    session: SessionDep,
    settings: SettingsDep,
    offers: OfferScope | None = None,
) -> HTMLResponse:
    """Technologies most frequent in the CV's best-matching offers that the CV lacks."""
    current = page_user(user)
    cv = await get_owned_cv(session, current, cv_id)
    scope = offers if offers is not None else default_offer_scope(settings)
    analysis = (
        await cv_gaps(session, cv, top_n=GAP_TOP_OFFERS, real_only=scope is OfferScope.REAL)
        if cv.embedding is not None
        else None
    )
    return render(
        request, "gaps.html", current, cv=cv, analysis=analysis, scope=scope, top=GAP_TOP_OFFERS
    )
