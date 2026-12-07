import asyncio
import os
from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from jobradar.db.session import get_session
from jobradar.main import create_app

PROJECT_ROOT = Path(__file__).resolve().parents[1]

# Separate database on the docker compose Postgres; recreated on every test session.
TEST_DATABASE_URL = os.environ.get(
    "JOBRADAR_TEST_DATABASE_URL",
    "postgresql+asyncpg://jobradar:jobradar@localhost:5433/jobradar_test",
)


async def _recreate_database(url: str) -> None:
    db_url = make_url(url)
    admin_engine = create_async_engine(
        db_url.set(database="postgres"), isolation_level="AUTOCOMMIT", poolclass=NullPool
    )
    try:
        async with admin_engine.connect() as conn:
            await conn.execute(text(f'DROP DATABASE IF EXISTS "{db_url.database}" WITH (FORCE)'))
            await conn.execute(text(f'CREATE DATABASE "{db_url.database}"'))
    finally:
        await admin_engine.dispose()


def alembic_config(url: str) -> Config:
    cfg = Config(str(PROJECT_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(PROJECT_ROOT / "migrations"))
    cfg.set_main_option("sqlalchemy.url", url)
    cfg.attributes["configure_logger"] = False
    return cfg


@pytest.fixture(scope="session")
def migrated_database() -> Iterator[str]:
    """Fresh test database migrated to head with Alembic (so migrations are tested too)."""
    asyncio.run(_recreate_database(TEST_DATABASE_URL))
    cfg = alembic_config(TEST_DATABASE_URL)
    command.upgrade(cfg, "head")
    yield TEST_DATABASE_URL
    command.downgrade(cfg, "base")


@pytest.fixture
async def db_session(migrated_database: str) -> AsyncIterator[AsyncSession]:
    """Session inside an outer transaction that is rolled back after each test.

    Code under test may call commit(): with create_savepoint it only releases a SAVEPOINT.
    """
    engine = create_async_engine(migrated_database, poolclass=NullPool)
    async with engine.connect() as conn:
        trans = await conn.begin()
        session = AsyncSession(
            bind=conn, expire_on_commit=False, join_transaction_mode="create_savepoint"
        )
        try:
            yield session
        finally:
            await session.close()
            await trans.rollback()
    await engine.dispose()


@pytest.fixture
async def client(db_session: AsyncSession) -> AsyncIterator[AsyncClient]:
    app = create_app()

    async def override_get_session() -> AsyncIterator[AsyncSession]:
        yield db_session

    app.dependency_overrides[get_session] = override_get_session
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac
