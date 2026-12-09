"""GET /metrics: Prometheus text format; behind a bearer token when one is configured."""

import secrets
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Response, status
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from jobradar.config import Settings, get_settings

router = APIRouter(tags=["monitoring"])


@router.get("/metrics", include_in_schema=False)
async def metrics(
    settings: Annotated[Settings, Depends(get_settings)],
    authorization: Annotated[str | None, Header()] = None,
) -> Response:
    if settings.api_metrics_port is not None:  # served on the internal port instead
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    if settings.metrics_token is not None:
        expected = f"Bearer {settings.metrics_token.get_secret_value()}"
        if authorization is None or not secrets.compare_digest(authorization, expected):
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="Metrics token required")
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
