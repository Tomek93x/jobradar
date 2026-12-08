"""drop approximate hnsw index

Approximate (HNSW) search applied WHERE only to its ~40 candidates, so filtered-out rows
(expired offers, demo offers with "only real", dead rows) pushed live offers out of the
results. Exact k-NN is fast enough at JobRadar's scale.

Revision ID: 11286745e9d8
Revises: 5b48e24b55cf
Create Date: 2026-12-08 19:30:33.613087

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "11286745e9d8"
down_revision: str | Sequence[str] | None = "5b48e24b55cf"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.drop_index(
        op.f("ix_job_offers_embedding_hnsw"),
        table_name="job_offers",
        postgresql_ops={"embedding": "vector_cosine_ops"},
        postgresql_using="hnsw",
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.create_index(
        op.f("ix_job_offers_embedding_hnsw"),
        "job_offers",
        ["embedding"],
        unique=False,
        postgresql_ops={"embedding": "vector_cosine_ops"},
        postgresql_using="hnsw",
    )
