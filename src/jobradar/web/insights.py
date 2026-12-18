"""Insight pages: "Braki w CV" (technology gaps) and "Rynek" (market statistics)."""

from dataclasses import asdict
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

from jobradar.auth import get_owned_cv
from jobradar.repositories.insights import cv_gaps
from jobradar.repositories.market import (
    SalaryStats,
    market_summary,
    salary_by_city,
    salary_by_column,
    salary_by_technology,
    scope_for,
    weekly_trend,
)
from jobradar.visibility import sees_private_offers
from jobradar.web.routes import (
    OfferScope,
    OptionalUserDep,
    SessionDep,
    SettingsDep,
    default_offer_scope,
    page_user,
    render,
    scope_context,
)
from jobradar.web.templating import WORK_MODE_LABELS

router = APIRouter(include_in_schema=False)

MARKET_PERIODS = {30: "30 dni", 90: "90 dni", 180: "180 dni"}
SENIORITY_ORDER = ["intern", "junior", "mid", "senior", "lead", "expert", "manager"]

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
        await cv_gaps(
            session,
            cv,
            top_n=GAP_TOP_OFFERS,
            real_only=scope is OfferScope.REAL,
            private=sees_private_offers(current, settings),
        )
        if cv.embedding is not None
        else None
    )
    return render(
        request, "gaps.html", current, cv=cv, analysis=analysis, scope=scope, top=GAP_TOP_OFFERS,
        **await scope_context(session, settings, scope, current),
    )  # fmt: skip


def _chart(stats: list[SalaryStats], label: Any = str) -> dict[str, Any]:
    return {"labels": [label(s.group) for s in stats], "rows": [asdict(s) for s in stats]}


@router.get("/app/market", name="market", response_class=HTMLResponse)
async def market_page(
    request: Request,
    user: OptionalUserDep,
    session: SessionDep,
    settings: SettingsDep,
    offers: OfferScope | None = None,
    days: int = 90,
) -> HTMLResponse:
    """Salary quartiles per level, technology, city and work mode; weekly trend."""
    current = page_user(user)
    scope = offers if offers is not None else default_offer_scope(settings)
    days = days if days in MARKET_PERIODS else 90
    market = scope_for(
        datetime.now(UTC),
        days,
        real_only=scope is OfferScope.REAL,
        private=sees_private_offers(current, settings),
    )
    levels = await salary_by_column(session, market, "seniority")
    levels.sort(key=lambda s: SENIORITY_ORDER.index(s.group) if s.group in SENIORITY_ORDER else 99)
    charts = {
        "seniority": _chart(levels),
        "technology": _chart(await salary_by_technology(session, market)),
        "city": _chart(await salary_by_city(session, market)),
        "work_mode": _chart(
            await salary_by_column(session, market, "work_mode"),
            lambda mode: WORK_MODE_LABELS.get(mode, mode),
        ),
    }
    trend = await weekly_trend(session, market)
    return render(
        request,
        "market.html",
        current,
        scope=scope,
        **await scope_context(session, settings, scope, current),
        days=days,
        periods=MARKET_PERIODS,
        summary=await market_summary(session, market),
        charts=charts,
        trend=trend,
        trend_chart={
            "labels": [w.week.strftime("%d.%m") for w in trend],
            "median": [w.median for w in trend],
            "median_4w": [w.median_4w for w in trend],
            "offers": [w.offers for w in trend],
        },
    )
