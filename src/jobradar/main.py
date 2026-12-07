from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from arq import create_pool
from arq.connections import RedisSettings
from fastapi import FastAPI

from jobradar import __version__
from jobradar.api.health import router as health_router
from jobradar.api.matches import router as matches_router
from jobradar.api.offers import router as offers_router
from jobradar.config import get_settings
from jobradar.db.session import get_engine
from jobradar.llm import create_match_scorer
from jobradar.queue import ArqJobQueue


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    redis = await create_pool(RedisSettings.from_dsn(settings.redis_url))
    app.state.job_queue = ArqJobQueue(redis)
    app.state.match_scorer = create_match_scorer(settings)
    try:
        yield
    finally:
        await app.state.match_scorer.aclose()
        await redis.aclose()
        await get_engine().dispose()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title=settings.app_name, version=__version__, lifespan=lifespan)
    app.include_router(health_router)
    app.include_router(offers_router)
    app.include_router(matches_router)
    return app


app = create_app()
