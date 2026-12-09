import asyncio
import base64
import json
import os
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from itsdangerous import TimestampSigner
from pydantic import SecretStr
from sqlalchemy import event, text
from sqlalchemy.engine import Connection, make_url
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from jobradar.api.matches import get_match_scorer
from jobradar.config import Settings, get_settings
from jobradar.db.session import get_session
from jobradar.embeddings import FakeEmbeddingProvider
from jobradar.llm import FakeMatchScorer, MatchScorer
from jobradar.llm.interview import FakeQuestionGenerator, get_question_generator
from jobradar.main import create_app
from jobradar.queue import EnqueueResult, JobQueue, JobState, get_job_queue
from jobradar.services.query_embedding import QueryEmbedder, get_query_embedder

PROJECT_ROOT = Path(__file__).resolve().parents[1]
TEST_SESSION_SECRET = "test-session-secret"
TEST_ADMIN_TOKEN = "test-admin-token"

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


@dataclass
class FakeJobQueue:
    """Records enqueued jobs instead of sending them to Redis.

    Mimics arq: a job id that was already enqueued is reported as a duplicate. Job states
    default to "pending" and can be set per job id; `fail_enqueue` simulates a Redis outage.
    """

    jobs: list[tuple[str, tuple[Any, ...]]] = field(default_factory=list)
    job_ids: list[str] = field(default_factory=list)
    states: dict[str, JobState] = field(default_factory=dict)
    fail_enqueue: bool = False

    async def enqueue(self, function: str, *args: Any, job_id: str | None = None) -> EnqueueResult:
        if self.fail_enqueue:
            return "failed"
        if job_id is not None:
            if job_id in self.job_ids:
                return "duplicate"
            self.job_ids.append(job_id)
        self.jobs.append((function, args))
        return "enqueued"

    async def job_state(self, job_id: str) -> JobState:
        return self.states.get(job_id, "pending" if job_id in self.job_ids else "unknown")


@pytest.fixture
def job_queue() -> FakeJobQueue:
    return FakeJobQueue()


@pytest.fixture
def match_scorer() -> FakeMatchScorer:
    return FakeMatchScorer()


@pytest.fixture
def app_settings() -> Settings:
    """Settings independent of the developer's local .env (which may enable real providers)."""
    return Settings(
        _env_file=None,
        llm_daily_limit_per_user=10,
        llm_daily_limit_per_ip=10,
        session_secret=SecretStr(TEST_SESSION_SECRET),
        admin_api_token=SecretStr(TEST_ADMIN_TOKEN),
    )


def login_as(client: AsyncClient, user_id: int) -> None:
    """Put a valid signed session cookie on the client (same format as Starlette's middleware)."""
    payload = base64.b64encode(json.dumps({"user_id": user_id}).encode())
    cookie = TimestampSigner(TEST_SESSION_SECRET).sign(payload).decode()
    client.cookies.set("jobradar_session", cookie)


@pytest.fixture
async def client(
    db_session: AsyncSession,
    job_queue: FakeJobQueue,
    match_scorer: MatchScorer,
    app_settings: Settings,
) -> AsyncIterator[AsyncClient]:
    # ASGITransport does not run the lifespan, so neither Redis nor the real engine is touched.
    app = create_app(app_settings)

    async def override_get_session() -> AsyncIterator[AsyncSession]:
        yield db_session

    def override_get_job_queue() -> JobQueue:
        return job_queue

    app.dependency_overrides[get_session] = override_get_session
    app.dependency_overrides[get_job_queue] = override_get_job_queue
    app.dependency_overrides[get_match_scorer] = lambda: match_scorer
    app.dependency_overrides[get_question_generator] = FakeQuestionGenerator
    query_embedder = QueryEmbedder(FakeEmbeddingProvider())
    app.dependency_overrides[get_query_embedder] = lambda: query_embedder
    app.dependency_overrides[get_settings] = lambda: app_settings
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac


@dataclass
class QueryCounter:
    statements: list[str] = field(default_factory=list)

    @property
    def selects(self) -> list[str]:
        return [s for s in self.statements if s.lstrip().upper().startswith("SELECT")]

    def reset(self) -> None:
        self.statements.clear()


@pytest.fixture
async def query_counter(db_session: AsyncSession) -> AsyncIterator[QueryCounter]:
    """Records every SQL statement sent on the test connection (used to catch N+1 queries)."""
    counter = QueryCounter()
    sync_conn = (await db_session.connection()).sync_connection
    assert sync_conn is not None

    def before_cursor_execute(
        conn: Connection,
        cursor: Any,
        statement: str,
        parameters: Any,
        context: Any,
        executemany: bool,
    ) -> None:
        counter.statements.append(statement)

    event.listen(sync_conn, "before_cursor_execute", before_cursor_execute)
    yield counter
    event.remove(sync_conn, "before_cursor_execute", before_cursor_execute)
