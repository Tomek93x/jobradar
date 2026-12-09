import asyncio
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from jobradar.db.session import get_session

router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    status: str


@router.get("/health", response_model=HealthResponse)
async def health() -> HealthResponse:
    """Liveness probe: the process is up and serving requests."""
    return HealthResponse(status="ok")


@router.get("/ready", response_model=HealthResponse)
async def ready(session: Annotated[AsyncSession, Depends(get_session)]) -> HealthResponse:
    """Readiness probe: the database answers. Failing pods get no traffic (but are not killed)."""
    try:
        await asyncio.wait_for(session.execute(text("SELECT 1")), timeout=2)
    except Exception as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail="database") from exc
    return HealthResponse(status="ok")
