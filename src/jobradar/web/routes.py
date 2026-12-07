"""Server-rendered pages (Jinja2 + HTMX)."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlalchemy.ext.asyncio import AsyncSession

from jobradar.auth import first_demo_user, get_optional_user, log_in, log_out
from jobradar.db.session import get_session
from jobradar.models import User
from jobradar.web.templating import templates

router = APIRouter(include_in_schema=False)

SessionDep = Annotated[AsyncSession, Depends(get_session)]
OptionalUserDep = Annotated[User | None, Depends(get_optional_user)]


def render(request: Request, name: str, user: User | None, **context: Any) -> HTMLResponse:
    return templates.TemplateResponse(request, name, {"current_user": user, **context})


@router.get("/", response_class=HTMLResponse, name="landing")
async def landing(request: Request, user: OptionalUserDep) -> HTMLResponse:
    return render(request, "landing.html", user)


@router.post("/demo/login", name="demo_login")
async def demo_login(request: Request, session: SessionDep) -> RedirectResponse:
    demo = await first_demo_user(session)
    if demo is None:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Demo account not set up (run jobradar seed)",
        )
    log_in(request, demo)
    return RedirectResponse(request.url_for("dashboard"), status.HTTP_303_SEE_OTHER)


@router.post("/logout", name="logout")
async def logout(request: Request) -> RedirectResponse:
    log_out(request)
    return RedirectResponse(request.url_for("landing"), status.HTTP_303_SEE_OTHER)


@router.get("/app", name="dashboard", response_model=None)
async def dashboard(request: Request, user: OptionalUserDep) -> Response:
    if user is None:
        return RedirectResponse(request.url_for("landing"), status.HTTP_303_SEE_OTHER)
    return render(request, "dashboard.html", user)
