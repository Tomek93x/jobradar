"""Database readiness: reachable, and (for pods starting after a deploy) migrated to head.

In Kubernetes the migrations run in a Job; the api and worker pods wait in an init container
(`jobradar wait-for-db --migrated`) until the schema is at the revision their code expects,
instead of starting against an old schema.
"""

import asyncio
import logging
import time
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

logger = logging.getLogger(__name__)

DEFAULT_ALEMBIC_INI = Path("alembic.ini")


def head_revision(alembic_ini: Path = DEFAULT_ALEMBIC_INI) -> str:
    """The newest migration shipped with this code."""
    config = Config(str(alembic_ini))
    script_location = Path(config.get_main_option("script_location") or "migrations")
    if not script_location.is_absolute():
        script_location = alembic_ini.parent / script_location
    config.set_main_option("script_location", str(script_location))
    head = ScriptDirectory.from_config(config).get_current_head()
    if head is None:
        raise RuntimeError("No Alembic migrations found")
    return head


async def database_revision(engine: AsyncEngine) -> str | None:
    """The revision the database is at; None when it was never migrated."""
    async with engine.connect() as conn:
        exists = await conn.scalar(text("SELECT to_regclass('alembic_version') IS NOT NULL"))
        if not exists:
            return None
        revision = await conn.scalar(text("SELECT version_num FROM alembic_version"))
        return str(revision) if revision is not None else None


async def ping(engine: AsyncEngine) -> None:
    async with engine.connect() as conn:
        await conn.execute(text("SELECT 1"))


async def wait_for_database(
    engine: AsyncEngine,
    *,
    expected_revision: str | None,
    wait_seconds: float,
    interval: float = 3.0,
) -> None:
    """Return once the database answers (and is at `expected_revision`, if given).

    Raises TimeoutError after `wait_seconds`; the last problem is in the message.
    """
    deadline = time.monotonic() + wait_seconds
    while True:
        try:
            if expected_revision is None:
                await ping(engine)
                return
            current = await database_revision(engine)
            if current == expected_revision:
                return
            problem = f"database at revision {current}, waiting for {expected_revision}"
        except Exception as exc:  # connection refused, DNS not ready yet, ...
            problem = f"database unavailable: {type(exc).__name__}: {exc}"
        if time.monotonic() >= deadline:
            raise TimeoutError(problem)
        logger.info("%s; retrying in %.0f s", problem, interval)
        await asyncio.sleep(interval)
