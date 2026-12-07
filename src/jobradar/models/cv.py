from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from jobradar.db.base import Base, TimestampMixin
from jobradar.models.vector import embedding_column_type

if TYPE_CHECKING:
    from jobradar.models.match import MatchResult
    from jobradar.models.user import User


class CV(TimestampMixin, Base):
    __tablename__ = "cvs"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(200))
    content: Mapped[str] = mapped_column(Text)
    # Filled asynchronously by a background job, hence nullable.
    embedding: Mapped[list[float] | None] = mapped_column(embedding_column_type(), nullable=True)

    user: Mapped["User"] = relationship(back_populates="cvs")
    matches: Mapped[list["MatchResult"]] = relationship(
        back_populates="cv", cascade="all, delete-orphan", passive_deletes=True
    )
