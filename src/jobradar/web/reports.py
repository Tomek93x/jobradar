"""Daily reports page: past reports, the match threshold, and "generate now"."""

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Form, HTTPException, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlalchemy import select

from jobradar.models import DailyReport
from jobradar.services.report import (
    create_report,
    email_configured,
    telegram_configured,
    threshold_for,
)
from jobradar.web.routes import OptionalUserDep, SessionDep, SettingsDep, page_user, render

router = APIRouter(include_in_schema=False)

REPORTS_SHOWN = 30


@router.get("/app/reports", name="reports", response_class=HTMLResponse)
async def reports_page(
    request: Request, user: OptionalUserDep, session: SessionDep, settings: SettingsDep
) -> Response:
    current = page_user(user)
    reports = (
        await session.scalars(
            select(DailyReport)
            .where(DailyReport.user_id == current.id)
            .order_by(DailyReport.report_date.desc())
            .limit(REPORTS_SHOWN)
        )
    ).all()
    return render(
        request,
        "reports.html",
        current,
        reports=reports,
        threshold=threshold_for(current, settings),
        email=email_configured(settings),
        telegram=telegram_configured(settings),
        report_hour_utc=settings.report_hour_utc,
        local=settings.environment == "local",
    )


@router.post("/app/reports/settings", name="report_settings")
async def save_threshold(
    request: Request,
    user: OptionalUserDep,
    session: SessionDep,
    threshold: Annotated[int, Form(ge=0, le=100)],
) -> Response:
    current = page_user(user)
    current.report_min_match = threshold
    await session.commit()
    return RedirectResponse(request.url_for("reports"), status_code=303)


@router.post("/app/reports/generate", name="generate_report")
async def generate_now(
    request: Request, user: OptionalUserDep, session: SessionDep, settings: SettingsDep
) -> Response:
    """Today's report on demand: stored and shown, not sent (the daily job sends)."""
    current = page_user(user)
    report = await create_report(session, current, settings, datetime.now(UTC), send=False)
    return RedirectResponse(request.url_for("report", report_id=report.id), status_code=303)


@router.get("/app/reports/{report_id}", name="report", response_class=HTMLResponse)
async def show_report(report_id: int, user: OptionalUserDep, session: SessionDep) -> Response:
    current = page_user(user)
    report = await session.get(DailyReport, report_id)
    if report is None or report.user_id != current.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Report not found")
    # Stored output of our own template (all values escaped when it was rendered).
    return HTMLResponse(report.html)
