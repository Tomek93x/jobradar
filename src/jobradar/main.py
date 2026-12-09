import logging
import secrets
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from arq import create_pool
from arq.connections import RedisSettings
from fastapi import FastAPI, Request
from fastapi.responses import RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from prometheus_client import start_http_server
from starlette.middleware.sessions import SessionMiddleware

from jobradar import __version__
from jobradar.api.health import router as health_router
from jobradar.api.matches import router as matches_router
from jobradar.api.metrics import router as metrics_router
from jobradar.api.offers import router as offers_router
from jobradar.config import Settings, get_settings
from jobradar.db.session import get_engine
from jobradar.llm.interview import create_question_generator
from jobradar.observability.instrumented import instrumented_embeddings, instrumented_scorer
from jobradar.observability.logs import configure_logging
from jobradar.observability.middleware import RequestContextMiddleware
from jobradar.queue import ArqJobQueue
from jobradar.services.query_embedding import QueryEmbedder
from jobradar.web.evaluation import router as evaluation_router
from jobradar.web.insights import router as insights_router
from jobradar.web.interview import router as interview_router
from jobradar.web.reports import router as reports_router
from jobradar.web.routes import LoginRequiredError
from jobradar.web.routes import router as web_router
from jobradar.web.templating import STATIC_DIR
from jobradar.web.tracker import router as tracker_router

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    redis = await create_pool(RedisSettings.from_dsn(settings.redis_url))
    app.state.job_queue = ArqJobQueue(redis)
    app.state.match_scorer = instrumented_scorer(settings)
    app.state.question_generator = create_question_generator(settings)
    app.state.query_embedder = QueryEmbedder(instrumented_embeddings(settings))
    if settings.api_metrics_port is not None:
        start_http_server(settings.api_metrics_port)
    try:
        yield
    finally:
        await app.state.match_scorer.aclose()
        await app.state.question_generator.aclose()
        await app.state.query_embedder.aclose()
        await redis.aclose()
        await get_engine().dispose()


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_format, settings.log_level)
    app = FastAPI(title=settings.app_name, version=__version__, lifespan=lifespan)

    if settings.session_secret is None:
        logger.warning(
            "JOBRADAR_SESSION_SECRET not set: using a random key, sessions reset on restart"
        )
    session_secret = (
        settings.session_secret.get_secret_value()
        if settings.session_secret
        else secrets.token_urlsafe(32)
    )
    app.add_middleware(
        SessionMiddleware,
        secret_key=session_secret,
        session_cookie="jobradar_session",
        max_age=7 * 24 * 3600,
        same_site="lax",  # cookie not sent on cross-site POSTs: basic CSRF protection
        https_only=settings.session_https_only,
    )
    # Outermost: the request id is set before anything else runs or logs.
    app.add_middleware(RequestContextMiddleware)
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    async def redirect_to_landing(request: Request, exc: Exception) -> Response:
        landing = str(request.url_for("landing"))
        if request.headers.get("HX-Request"):
            # A redirect would be swapped into the page fragment; ask HTMX to navigate instead.
            return Response(status_code=200, headers={"HX-Redirect": landing})
        return RedirectResponse(landing, status_code=303)

    app.add_exception_handler(LoginRequiredError, redirect_to_landing)
    app.include_router(web_router)
    app.include_router(tracker_router)
    app.include_router(reports_router)
    app.include_router(insights_router)
    app.include_router(interview_router)
    app.include_router(evaluation_router)
    app.include_router(health_router)
    app.include_router(offers_router)
    app.include_router(matches_router)
    app.include_router(metrics_router)
    return app


app = create_app()
