"""Application tracker pages: kanban board (HTMX), entry details with notes and history."""

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Form, HTTPException, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from jobradar.models import Application, ApplicationStatus, User
from jobradar.services.tracker import (
    TrackerError,
    board,
    change_status,
    delete_application,
    follow_up_since,
    get_application,
    mark_followed_up,
    needs_follow_up,
    neighbour,
    track_offer,
    update_notes,
)
from jobradar.visibility import sees_private_offers
from jobradar.web.routes import (
    OptionalUserDep,
    SessionDep,
    SettingsDep,
    fragment,
    page_user,
    render,
)

router = APIRouter(include_in_schema=False)

EVENT_LABELS = {
    "created": "Zapisano w trackerze",
    "status": "Zmiana statusu",
    "notes": "Zmiana notatek",
    "follow_up": "Follow-up wysłany",
}


def _context(now: datetime) -> dict[str, object]:
    return {
        "event_labels": EVENT_LABELS,
        "neighbour": neighbour,
        "needs_follow_up": lambda a: needs_follow_up(a, now),
        "days_since": lambda a: (now - follow_up_since(a)).days,
        "now": now,
    }


async def _owned(session: SessionDep, user: User, application_id: int) -> Application:
    application = await get_application(session, user.id, application_id)
    if application is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Application not found")
    return application


def _is_htmx(request: Request) -> bool:
    return request.headers.get("HX-Request") == "true"


async def _board_response(request: Request, session: SessionDep, user: User) -> Response:
    if not _is_htmx(request):
        return RedirectResponse(request.url_for("tracker"), status_code=303)
    now = datetime.now(UTC)
    columns = await board(session, user.id)
    return fragment(request, "_tracker_board.html", columns=columns, **_context(now))


@router.get("/app/tracker", name="tracker", response_class=HTMLResponse)
async def tracker_page(request: Request, user: OptionalUserDep, session: SessionDep) -> Response:
    current = page_user(user)
    now = datetime.now(UTC)
    columns = await board(session, current.id)
    due = [a for column in columns for a in column.items if needs_follow_up(a, now)]
    return render(request, "tracker.html", current, columns=columns, due=due, **_context(now))


@router.post("/app/tracker/offers/{offer_id}", name="track_offer")
async def track(
    request: Request,
    offer_id: int,
    user: OptionalUserDep,
    session: SessionDep,
    settings: SettingsDep,
) -> Response:
    current = page_user(user)
    try:
        application, _ = await track_offer(
            session,
            current.id,
            offer_id,
            datetime.now(UTC),
            private=sees_private_offers(current, settings),
        )
    except TrackerError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    if _is_htmx(request):
        return fragment(request, "_tracked.html", application=application)
    return RedirectResponse(
        request.url_for("tracker_entry", application_id=application.id), status_code=303
    )


@router.post("/app/tracker/{application_id}/status", name="tracker_status")
async def set_status(
    request: Request,
    application_id: int,
    user: OptionalUserDep,
    session: SessionDep,
    new_status: Annotated[ApplicationStatus, Form(alias="status")],
    back: Annotated[str, Form()] = "board",
) -> Response:
    """HTMX (board buttons, drag and drop) gets the redrawn board; plain forms a redirect."""
    current = page_user(user)
    application = await _owned(session, current, application_id)
    await change_status(session, application, new_status, datetime.now(UTC))
    if back == "entry" and not _is_htmx(request):
        return RedirectResponse(
            request.url_for("tracker_entry", application_id=application.id), status_code=303
        )
    return await _board_response(request, session, current)


@router.post("/app/tracker/{application_id}/follow-up", name="tracker_follow_up")
async def followed_up(
    request: Request, application_id: int, user: OptionalUserDep, session: SessionDep
) -> Response:
    current = page_user(user)
    application = await _owned(session, current, application_id)
    await mark_followed_up(session, application, datetime.now(UTC))
    return await _board_response(request, session, current)


@router.get("/app/tracker/{application_id}", name="tracker_entry", response_class=HTMLResponse)
async def entry_page(
    request: Request, application_id: int, user: OptionalUserDep, session: SessionDep
) -> Response:
    current = page_user(user)
    application = await _owned(session, current, application_id)
    return render(
        request, "tracker_entry.html", current, application=application,
        **_context(datetime.now(UTC)),
    )  # fmt: skip


@router.post("/app/tracker/{application_id}/notes", name="tracker_notes")
async def save_notes(
    request: Request,
    application_id: int,
    user: OptionalUserDep,
    session: SessionDep,
    notes: Annotated[str, Form()] = "",
) -> Response:
    current = page_user(user)
    application = await _owned(session, current, application_id)
    try:
        await update_notes(session, application, notes, datetime.now(UTC))
    except TrackerError as exc:
        response = render(
            request, "tracker_entry.html", current, application=application, error=str(exc),
            draft=notes, **_context(datetime.now(UTC)),
        )  # fmt: skip
        response.status_code = status.HTTP_422_UNPROCESSABLE_CONTENT
        return response
    return RedirectResponse(
        request.url_for("tracker_entry", application_id=application.id), status_code=303
    )


@router.post("/app/tracker/{application_id}/delete", name="tracker_delete")
async def delete(
    request: Request, application_id: int, user: OptionalUserDep, session: SessionDep
) -> Response:
    current = page_user(user)
    application = await _owned(session, current, application_id)
    await delete_application(session, application)
    return RedirectResponse(request.url_for("tracker"), status_code=303)
