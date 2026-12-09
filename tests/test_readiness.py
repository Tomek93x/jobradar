"""Readiness: /ready probe and `jobradar wait-for-db` (init containers in Kubernetes)."""

from collections.abc import AsyncIterator

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from jobradar import cli
from jobradar.config import Settings, get_settings
from jobradar.db.readiness import database_revision, head_revision, wait_for_database
from jobradar.db.session import get_session
from jobradar.main import create_app
from tests.conftest import PROJECT_ROOT


async def test_database_is_at_the_head_revision(migrated_database: str) -> None:
    engine = create_async_engine(migrated_database)
    try:
        head = head_revision(PROJECT_ROOT / "alembic.ini")
        assert await database_revision(engine) == head
        await wait_for_database(engine, expected_revision=head, wait_seconds=0)
        with pytest.raises(TimeoutError, match="waiting for future"):
            await wait_for_database(engine, expected_revision="future", wait_seconds=0)
    finally:
        await engine.dispose()


async def test_unreachable_database_times_out() -> None:
    engine = create_async_engine("postgresql+asyncpg://nobody:x@127.0.0.1:1/none")
    try:
        with pytest.raises(TimeoutError, match="database unavailable"):
            await wait_for_database(engine, expected_revision=None, wait_seconds=0.2, interval=0.1)
    finally:
        await engine.dispose()


async def test_ready_probe(client: AsyncClient, app_settings: Settings) -> None:
    assert (await client.get("/ready")).json() == {"status": "ok"}

    class Broken:
        async def execute(self, *args: object) -> None:
            raise ConnectionError("database down")

    async def broken_session() -> AsyncIterator[AsyncSession]:
        yield Broken()  # type: ignore[misc]

    app = create_app(app_settings)
    app.dependency_overrides[get_session] = broken_session
    app.dependency_overrides[get_settings] = lambda: app_settings
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as broken:
        response = await broken.get("/ready")
    assert response.status_code == 503
    assert (await client.get("/health")).status_code == 200  # liveness does not touch the DB


def test_cli_wait_for_db(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = []

    async def fake_wait(migrated: bool, wait_seconds: float) -> None:
        calls.append((migrated, wait_seconds))
        if wait_seconds < 1:
            raise TimeoutError("database unavailable")

    monkeypatch.setattr(cli, "_wait_for_db", fake_wait)
    cli.main(["wait-for-db", "--migrated", "--timeout", "60"])
    with pytest.raises(SystemExit, match="Database not ready"):
        cli.main(["wait-for-db", "--timeout", "0.5"])
    assert calls == [(True, 60.0), (False, 0.5)]
