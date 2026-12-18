"""user is_owner

Revision ID: 5b7e2c1d9f3a
Revises: 298a588bd9aa
Create Date: 2026-12-18 12:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "5b7e2c1d9f3a"
down_revision: str | Sequence[str] | None = "298a588bd9aa"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "users", sa.Column("is_owner", sa.Boolean(), server_default="false", nullable=False)
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("users", "is_owner")
