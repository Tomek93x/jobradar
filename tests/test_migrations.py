from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import Connection, text
from sqlalchemy.ext.asyncio import AsyncSession

import jobradar.models  # noqa: F401  (registers all tables)
from jobradar.db.base import Base


def _diff(connection: Connection) -> list[object]:
    ctx = MigrationContext.configure(connection, opts={"compare_type": True})
    return list(compare_metadata(ctx, Base.metadata))


async def test_migrations_match_models(db_session: AsyncSession) -> None:
    conn = await db_session.connection()
    diff = await conn.run_sync(_diff)
    assert diff == [], f"Models and migrations are out of sync: {diff}"


async def test_pgvector_extension_is_installed(db_session: AsyncSession) -> None:
    result = await db_session.execute(
        text("SELECT extname FROM pg_extension WHERE extname = 'vector'")
    )
    assert result.scalar_one() == "vector"
