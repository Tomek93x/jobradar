"""offer full text search

Revision ID: c4fab022b862
Revises: a0853e9f2aed
Create Date: 2026-12-09 11:33:24.706119

"""

from collections.abc import Sequence

import pgvector.sqlalchemy  # noqa: F401  (autogenerate renders Vector columns with it)
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "c4fab022b862"
down_revision: str | Sequence[str] | None = "a0853e9f2aed"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


# Frozen copy of the expression (models.offer.SEARCH_VECTOR_SQL at this revision).
SEARCH_VECTOR_SQL = (
    "setweight(to_tsvector('english'::regconfig, coalesce(title, '')), 'A') || "
    "setweight(to_tsvector('jobradar_simple'::regconfig, coalesce(title, '')), 'A') || "
    "setweight(jsonb_to_tsvector('jobradar_simple'::regconfig, technologies, "
    "'[\"string\"]'), 'B') || "
    "setweight(to_tsvector('english'::regconfig, coalesce(description, '')), 'C') || "
    "setweight(to_tsvector('jobradar_simple'::regconfig, coalesce(description, '')), 'C')"
)


def upgrade() -> None:
    """Upgrade schema."""
    # `simple` (no stemming; Postgres ships no Polish dictionary) behind unaccent.
    op.execute("CREATE EXTENSION IF NOT EXISTS unaccent")
    op.execute("CREATE TEXT SEARCH CONFIGURATION jobradar_simple (COPY = simple)")
    op.execute(
        "ALTER TEXT SEARCH CONFIGURATION jobradar_simple "
        "ALTER MAPPING FOR hword, hword_part, word WITH unaccent, simple"
    )
    op.add_column(
        "job_offers",
        sa.Column(
            "search_vector",
            postgresql.TSVECTOR(),
            sa.Computed(SEARCH_VECTOR_SQL, persisted=True),
            nullable=False,
        ),
    )
    op.create_index(
        "ix_job_offers_search_vector",
        "job_offers",
        ["search_vector"],
        unique=False,
        postgresql_using="gin",
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index("ix_job_offers_search_vector", table_name="job_offers", postgresql_using="gin")
    op.drop_column("job_offers", "search_vector")
    op.execute("DROP TEXT SEARCH CONFIGURATION jobradar_simple")
    # unaccent stays: dropping an extension other objects may use is not worth the risk.
