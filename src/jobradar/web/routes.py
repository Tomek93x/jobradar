"""Server-rendered pages (Jinja2 + HTMX)."""

import asyncio
import enum
import logging
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any
from urllib.parse import urlencode

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    UploadFile,
    status,
)
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from jobradar.api.matches import get_match_scorer
from jobradar.auth import (
    client_ip,
    first_demo_user,
    get_optional_user,
    get_owned_cv,
    is_admin_token,
    log_in,
    log_out,
    owner_account,
)
from jobradar.config import Settings, get_settings
from jobradar.cv_input import (
    MAX_CV_CHARS,
    MAX_PDF_BYTES,
    MAX_PDF_PAGES,
    MIN_CV_CHARS,
    CvInputError,
    extract_pdf_text,
    normalize_cv_text,
)
from jobradar.db.session import get_session
from jobradar.llm import MatchScorer
from jobradar.llm.interview import QuestionGenerator, get_question_generator
from jobradar.matching_scale import match_level, match_percent
from jobradar.models import CV, JobOffer, OfferLink, User, WorkMode
from jobradar.queue import ASSESS_MATCH, EMBED_CVS, JobQueue, get_job_queue
from jobradar.repositories import offers as offers_repo
from jobradar.repositories.fetch_stats import duplicate_offers, recent_runs, source_totals
from jobradar.repositories.matching import similarity_for_offer, top_offers_for_cv
from jobradar.repositories.offer_browse import (
    REAL_SOURCES,
    OfferFilters,
    OfferSort,
    browse_offers,
    filter_options,
    has_matchable_real_offers,
    search_offers,
)
from jobradar.repositories.search import MAX_QUERY_CHARS, SearchHit
from jobradar.services.assessment import (
    QuotaExceededError,
    assessment_job_id,
    current_assessments,
    get_quota,
    input_hash_for,
    quota_subject_for,
    release_reservation,
    reserve_quota,
)
from jobradar.services.fx import latest_rates
from jobradar.services.guests import delete_guest, save_guest_cv
from jobradar.services.interview import current_prep
from jobradar.services.query_embedding import QueryEmbedder, get_query_embedder
from jobradar.services.tracker import tracked_statuses
from jobradar.sources.registry import statuses
from jobradar.visibility import PRIVATE_SOURCES, sees_private_offers
from jobradar.web.templating import templates

MATCH_LIST_SIZE = 20

logger = logging.getLogger(__name__)


class OfferScope(enum.StrEnum):
    REAL = "real"  # fetched from job sources
    ALL = "all"  # including the demo offers


def default_offer_scope(settings: Settings) -> OfferScope:
    """Locally (where scrapers run) the real offers matter; the public demo shows all."""
    return OfferScope.REAL if settings.environment == "local" else OfferScope.ALL


async def scope_context(
    session: AsyncSession, settings: Settings, scope: OfferScope, user: User
) -> dict[str, Any]:
    """Template flags for the "only real / all" toggle and for owner-only hints.

    `local`: the owner's machine, where CLI hints make sense; the public demo gets plain text.
    `real_toggle`: "only real offers" is offered on the public demo only once a real offer can
    actually be matched (has an embedding); locally, or when it is already selected, always.
    """
    local = settings.environment == "local"
    real_toggle = (
        local
        or scope is OfferScope.REAL
        or await has_matchable_real_offers(session, private=sees_private_offers(user, settings))
    )
    return {"local": local, "real_toggle": real_toggle}


router = APIRouter(include_in_schema=False)

SessionDep = Annotated[AsyncSession, Depends(get_session)]
OptionalUserDep = Annotated[User | None, Depends(get_optional_user)]
SettingsDep = Annotated[Settings, Depends(get_settings)]
ScorerDep = Annotated[MatchScorer, Depends(get_match_scorer)]
QueueDep = Annotated[JobQueue, Depends(get_job_queue)]


class LoginRequiredError(Exception):
    """Raised by page handlers; turned into a redirect to the landing page."""


def page_user(user: User | None) -> User:
    if user is None:
        raise LoginRequiredError
    return user


def scale(similarity: float, settings: Settings) -> dict[str, Any]:
    percent = match_percent(
        similarity, settings.similarity_scale_low, settings.similarity_scale_high
    )
    return {"percent": percent, "level": match_level(percent)}


def render(request: Request, name: str, user: User | None, **context: Any) -> HTMLResponse:
    # `rates` (NBP, for salaries in PLN) is loaded only by pages that show salaries.
    defaults: dict[str, Any] = {"current_user": user, "rates": {}}
    return templates.TemplateResponse(request, name, {**defaults, **context})


@router.get("/", response_class=HTMLResponse, name="landing")
async def landing(request: Request, user: OptionalUserDep, deleted: bool = False) -> HTMLResponse:
    return render(request, "landing.html", user, cv_deleted=deleted)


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


@router.get("/owner/login", name="owner_login", response_class=HTMLResponse)
async def owner_login_form(
    request: Request, user: OptionalUserDep, settings: SettingsDep
) -> HTMLResponse:
    """The owner's login (admin token): unlocks the offers scraped from job portals."""
    if settings.admin_api_token is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    return render(request, "owner_login.html", user, error=None)


@router.post("/owner/login", name="owner_login_submit", response_model=None)
async def owner_login(
    request: Request,
    session: SessionDep,
    settings: SettingsDep,
    token: Annotated[str, Form(max_length=500)] = "",
) -> Response:
    if settings.admin_api_token is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    if not is_admin_token(token, settings):
        logger.warning("Failed owner login from %s", client_ip(request))
        response = render(request, "owner_login.html", None, error="Nieprawidłowy token.")
        response.status_code = status.HTTP_403_FORBIDDEN
        return response
    log_in(request, await owner_account(session))
    return RedirectResponse(request.url_for("dashboard"), status.HTTP_303_SEE_OTHER)


@router.post("/logout", name="logout")
async def logout(request: Request, user: OptionalUserDep, session: SessionDep) -> RedirectResponse:
    # A guest cannot log back in, so their data would only wait for the purge: delete it now.
    deleted = user is not None and user.is_guest
    if user is not None and user.is_guest:
        await delete_guest(session, user)
    log_out(request)
    url = request.url_for("landing")
    return RedirectResponse(
        f"{url}?deleted=true" if deleted else str(url), status.HTTP_303_SEE_OTHER
    )


@router.post("/app/cv/delete", name="delete_my_cv")
async def delete_my_cv(
    request: Request, user: OptionalUserDep, session: SessionDep
) -> RedirectResponse:
    """'Usuń moje CV teraz': delete the guest's CV, assessments and account immediately."""
    current = page_user(user)
    if not current.is_guest:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="Only guest CVs can be deleted")
    await delete_guest(session, current)
    log_out(request)
    return RedirectResponse(f"{request.url_for('landing')}?deleted=true", status.HTTP_303_SEE_OTHER)


@router.get("/app", name="dashboard", response_model=None)
async def dashboard(request: Request, user: OptionalUserDep, session: SessionDep) -> Response:
    current = page_user(user)
    first_cv = await session.scalar(
        select(CV.id).where(CV.user_id == current.id).order_by(CV.id).limit(1)
    )
    if first_cv is not None:
        return RedirectResponse(
            request.url_for("cv_matches", cv_id=first_cv), status.HTTP_303_SEE_OTHER
        )
    return render(request, "dashboard.html", current)


@router.get("/app/cvs/{cv_id}", name="cv_matches", response_class=HTMLResponse)
async def cv_matches(
    request: Request,
    cv_id: int,
    user: OptionalUserDep,
    session: SessionDep,
    settings: SettingsDep,
    scorer: ScorerDep,
    queue: QueueDep,
    offers: OfferScope | None = None,
) -> HTMLResponse:
    """Best offers for the CV; `?offers=real` (fetched from job sources) or `?offers=all`."""
    current = page_user(user)
    cv = await get_owned_cv(session, current, cv_id)
    scope = offers if offers is not None else default_offer_scope(settings)
    if cv.embedding is None:
        await queue.enqueue(EMBED_CVS, [cv.id])
        return render(
            request, "cv.html", current, cv=cv, matches=None, scope=scope,
            **await scope_context(session, settings, scope, current),
        )  # fmt: skip

    rows = await top_offers_for_cv(
        session,
        cv.id,
        MATCH_LIST_SIZE,
        real_only=scope is OfferScope.REAL,
        private=sees_private_offers(current, settings),
    )
    assessments = await current_assessments(session, scorer.model, cv, [o for o, _ in rows])
    matches = [
        {
            "offer": offer,
            "similarity": similarity,
            "assessment": assessments.get(offer.id),
            **scale(similarity, settings),
        }
        for offer, similarity in rows
    ]
    rates = await latest_rates(session)
    return render(
        request, "cv.html", current, cv=cv, matches=matches, scope=scope, rates=rates,
        **await scope_context(session, settings, scope, current),
    )  # fmt: skip


@router.get("/app/cvs/{cv_id}/offers/{offer_id}", name="offer_detail", response_class=HTMLResponse)
async def offer_detail(
    request: Request,
    cv_id: int,
    offer_id: int,
    user: OptionalUserDep,
    session: SessionDep,
    settings: SettingsDep,
    scorer: ScorerDep,
    interviewer: Annotated[QuestionGenerator, Depends(get_question_generator)],
) -> HTMLResponse:
    current = page_user(user)
    cv, offer = await load_pair(session, current, cv_id, offer_id, settings)
    similarity = await similarity_for_offer(session, cv.id, offer.id)
    assessment = (await current_assessments(session, scorer.model, cv, [offer])).get(offer.id)
    links = (
        await session.execute(
            select(OfferLink).where(OfferLink.offer_id == offer.id).order_by(OfferLink.id)
        )
    ).scalars()
    quota = await get_quota(session, quota_subject_for(current, client_ip(request), settings))
    return render(
        request,
        "offer.html",
        current,
        cv=cv,
        offer=offer,
        match=scale(similarity, settings) if similarity is not None else None,
        assessment=assessment,
        prep=await current_prep(session, interviewer.model, cv, offer),
        quota=quota,
        links=list(links),
        rates=await latest_rates(session),
        tracked=await tracked_statuses(session, current.id, [offer.id]),
    )


# --- AI assessment (background job + HTMX polling) ---

POLL_INTERVAL_SECONDS = 2
MAX_POLLS = 60  # ~2 minutes; then the UI reports a problem instead of spinning forever


def fragment(request: Request, name: str, **context: Any) -> HTMLResponse:
    return templates.TemplateResponse(request, name, context)


async def load_pair(
    session: AsyncSession, user: User, cv_id: int, offer_id: int, settings: Settings
) -> tuple[CV, JobOffer]:
    """The user's CV and an offer they may see (404 for an offer private to the owner)."""
    cv = await get_owned_cv(session, user, cv_id)
    offer = await offers_repo.get_offer(
        session, offer_id, private=sees_private_offers(user, settings)
    )
    if offer is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Offer not found")
    return cv, offer


@router.post(
    "/app/cvs/{cv_id}/offers/{offer_id}/assessment",
    name="start_assessment",
    response_class=HTMLResponse,
)
async def start_assessment(
    request: Request,
    cv_id: int,
    offer_id: int,
    user: OptionalUserDep,
    session: SessionDep,
    settings: SettingsDep,
    scorer: ScorerDep,
    queue: QueueDep,
) -> HTMLResponse:
    current = page_user(user)
    cv, offer = await load_pair(session, current, cv_id, offer_id, settings)
    ids = {"cv_id": cv.id, "offer_id": offer.id}

    input_hash = input_hash_for(scorer.model, cv, offer)
    cached = (await current_assessments(session, scorer.model, cv, [offer])).get(offer.id)
    if cached is not None:
        return fragment(request, "_assessment.html", assessment=cached)

    subject = quota_subject_for(current, client_ip(request), settings)
    try:
        (reservation,) = await reserve_quota(session, subject, scorer.model, 1)
    except QuotaExceededError as exc:
        return fragment(request, "_assessment_limit.html", quota=exc.quota, **ids)

    job_id = assessment_job_id(cv.id, offer.id, input_hash)
    result = await queue.enqueue(ASSESS_MATCH, cv.id, offer.id, reservation.id, job_id=job_id)
    if result != "enqueued":
        # "duplicate": the same assessment is already running and will be shown when done.
        await release_reservation(session, reservation.id)
    if result == "failed":
        return fragment(
            request,
            "_assessment_error.html",
            message="Kolejka zadań jest chwilowo niedostępna. Spróbuj ponownie za chwilę.",
            **ids,
        )
    return fragment(request, "_assessment_pending.html", job_id=job_id, poll=1, **ids)


@router.get(
    "/app/cvs/{cv_id}/offers/{offer_id}/assessment",
    name="poll_assessment",
    response_class=HTMLResponse,
)
async def poll_assessment(
    request: Request,
    cv_id: int,
    offer_id: int,
    job: str,
    user: OptionalUserDep,
    session: SessionDep,
    settings: SettingsDep,
    scorer: ScorerDep,
    queue: QueueDep,
    poll: int = 1,
) -> HTMLResponse:
    current = page_user(user)
    cv, offer = await load_pair(session, current, cv_id, offer_id, settings)
    ids = {"cv_id": cv.id, "offer_id": offer.id}

    done = (await current_assessments(session, scorer.model, cv, [offer])).get(offer.id)
    if done is not None:
        return fragment(request, "_assessment.html", assessment=done)

    state = await queue.job_state(job)
    if state == "pending" and poll < MAX_POLLS:
        return fragment(request, "_assessment_pending.html", job_id=job, poll=poll + 1, **ids)
    message = (
        "Ocena trwa dłużej niż zwykle. Spróbuj ponownie za chwilę."
        if state == "pending"
        else "Nie udało się uzyskać oceny AI (usługa modelu może być przeciążona). "
        "Nie wliczyliśmy tej próby do limitu."
    )
    return fragment(request, "_assessment_error.html", message=message, **ids)


# --- own CV (guest accounts) ---


def cv_form(
    request: Request,
    user: User | None,
    settings: Settings,
    *,
    text: str = "",
    error: str | None = None,
    status_code: int = 200,
) -> HTMLResponse:
    response = render(
        request,
        "cv_new.html",
        user,
        text=text,
        error=error,
        limits={
            "min_chars": MIN_CV_CHARS,
            "max_chars": MAX_CV_CHARS,
            "max_mb": MAX_PDF_BYTES // (1024 * 1024),
            "max_pages": MAX_PDF_PAGES,
            "ttl_hours": settings.guest_cv_ttl_hours,
        },
    )
    response.status_code = status_code
    return response


@router.get("/cv/new", name="new_cv", response_class=HTMLResponse)
async def new_cv(request: Request, user: OptionalUserDep, settings: SettingsDep) -> HTMLResponse:
    return cv_form(request, user, settings)


@router.post("/cv", name="upload_cv", response_model=None)
async def upload_cv(
    request: Request,
    user: OptionalUserDep,
    session: SessionDep,
    settings: SettingsDep,
    queue: QueueDep,
    text: Annotated[str, Form(max_length=MAX_CV_CHARS * 2)] = "",
    file: Annotated[UploadFile | None, File()] = None,
    consent: Annotated[bool, Form()] = False,
) -> Response:
    """Paste or upload (PDF) a CV: the visitor becomes a guest who owns it for 24 h."""
    if not consent:
        return cv_form(
            request,
            user,
            settings,
            text=text,
            error="Zaznacz zgodę na przetworzenie CV przez Google Gemini.",
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        )
    try:
        if file is not None and file.filename:
            data = await file.read(MAX_PDF_BYTES + 1)
            content = await asyncio.to_thread(extract_pdf_text, data)
        elif text.strip():
            content = normalize_cv_text(text)
        else:
            raise CvInputError("Wklej tekst CV albo wybierz plik PDF.")
    except CvInputError as exc:
        return cv_form(
            request,
            user,
            settings,
            text=text,
            error=str(exc),
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        )

    try:
        cv = await save_guest_cv(
            session, user, content, client_ip=client_ip(request), settings=settings
        )
    except QuotaExceededError as exc:
        if user is not None:
            await session.refresh(user)  # the rollback in reserve_quota expired it
        return cv_form(
            request,
            user,
            settings,
            text=text,
            error=f"Z Twojego adresu wgrano już {exc.quota.limit} CV w ciągu doby. "
            "Spróbuj ponownie jutro.",
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        )
    if user is None or user.id != cv.user_id:
        log_in(request, cv.user)
    await queue.enqueue(EMBED_CVS, [cv.id])
    return RedirectResponse(request.url_for("cv_matches", cv_id=cv.id), status.HTTP_303_SEE_OTHER)


# --- job sources panel ---


@router.get("/app/sources", name="sources_panel", response_class=HTMLResponse)
async def sources_panel(
    request: Request, user: OptionalUserDep, session: SessionDep, settings: SettingsDep
) -> HTMLResponse:
    """Status of every job source, offer counts and the history of fetch runs.

    Sources scraped from portals are private to the owner: anyone else sees them marked
    "prywatne", without counts, and without their runs in the history.
    """
    current = page_user(user)
    private = sees_private_offers(current, settings)
    now = datetime.now(UTC)
    totals = await source_totals(session, now)
    hidden = frozenset() if private else PRIVATE_SOURCES
    return render(
        request,
        "sources.html",
        current,
        environment=settings.environment,
        local=settings.environment == "local",
        private=private,
        private_sources=hidden,
        sources=[
            (status, None if status.info.name in hidden else totals.get(status.info.name))
            for status in statuses(settings)
        ],
        runs=[run for run in await recent_runs(session) if run.source not in hidden],
        duplicates=await duplicate_offers(session) if private else None,
    )


# --- all offers ---

OFFERS_PAGE_SIZE = 30
ADDED_WITHIN = {
    "24h": ("ostatnie 24 h", timedelta(days=1)),
    "3d": ("ostatnie 3 dni", timedelta(days=3)),
    "7d": ("ostatni tydzień", timedelta(days=7)),
    "30d": ("ostatnie 30 dni", timedelta(days=30)),
}


def _blank_to_none(value: str | None) -> str | None:
    return value.strip() if value and value.strip() else None


@router.get("/app/offers", name="all_offers", response_class=HTMLResponse)
async def all_offers(
    request: Request,
    user: OptionalUserDep,
    session: SessionDep,
    settings: SettingsDep,
    embedder: Annotated[QueryEmbedder, Depends(get_query_embedder)],
    source: str | None = None,
    tech: str | None = None,
    level: str | None = None,
    mode: str | None = None,
    salary_from: str | None = None,
    added: str | None = None,
    sort: str | None = None,
    q: Annotated[str, Query(max_length=MAX_QUERY_CHARS)] = "",
    page: Annotated[int, Query(ge=1, le=1000)] = 1,
) -> HTMLResponse:
    """Every active offer with filters, newest first, with links to the original postings.

    A missing `source` means the default (real offers locally, everything elsewhere); an empty
    one, as sent by the form's "wszystkie" option, means every source.
    """
    current = page_user(user)
    private = sees_private_offers(current, settings)
    if source is None:
        source = REAL_SOURCES if default_offer_scope(settings) is OfferScope.REAL else ""
    salary = _blank_to_none(salary_from)
    filters = OfferFilters(
        source=_blank_to_none(source),
        technology=_blank_to_none(tech),
        seniority=_blank_to_none(level),
        work_mode=WorkMode(mode) if mode in set(WorkMode) else None,
        salary_from=int(salary) if salary and salary.isdigit() else None,
        added_within=ADDED_WITHIN[added][1] if added in ADDED_WITHIN else None,
    )
    now = datetime.now(UTC)
    order = OfferSort(sort) if sort in set(OfferSort) else OfferSort.NEWEST
    q = q.strip()
    hits: dict[int, SearchHit] = {}
    if q:  # a search query: hybrid relevance order instead of the sort option
        found, total = await search_offers(
            session,
            filters,
            now,
            text=q,
            vector=await embedder.embed(q),
            limit=OFFERS_PAGE_SIZE,
            offset=(page - 1) * OFFERS_PAGE_SIZE,
            private=private,
        )
        offers = [offer for offer, _ in found]
        hits = {offer.id: hit for offer, hit in found}
    else:
        offers, total = await browse_offers(
            session,
            filters,
            now,
            limit=OFFERS_PAGE_SIZE,
            offset=(page - 1) * OFFERS_PAGE_SIZE,
            sort=order,
            private=private,
        )
    pages = max(1, -(-total // OFFERS_PAGE_SIZE))
    query = {k: v for k, v in request.query_params.items() if k != "page"}
    query["source"] = source  # keep the effective source when paging
    return render(
        request,
        "offers.html",
        current,
        offers=offers,
        total=total,
        page=page,
        pages=pages,
        filters=filters,
        selected={"source": source, "tech": tech or "", "level": level or "", "mode": mode or "",
                  "salary_from": salary or "", "added": added or "", "sort": order.value,
                  "q": q},
        hits=hits,
        options=await filter_options(session, private=private),
        added_choices=ADDED_WITHIN,
        page_url=lambda n: f"{request.url_for('all_offers')}?{urlencode({**query, 'page': n})}",
        real_sources=REAL_SOURCES,
        **await scope_context(
            session,
            settings,
            OfferScope.REAL if source == REAL_SOURCES else OfferScope.ALL,
            current,
        ),
        rates=await latest_rates(session),
        tracked=await tracked_statuses(session, current.id, [o.id for o in offers]),
    )  # fmt: skip
