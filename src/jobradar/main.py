from fastapi import FastAPI

from jobradar import __version__
from jobradar.api.health import router as health_router
from jobradar.api.offers import router as offers_router
from jobradar.config import get_settings


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title=settings.app_name, version=__version__)
    app.include_router(health_router)
    app.include_router(offers_router)
    return app


app = create_app()
