from typing import TYPE_CHECKING

from sqlalchemy import Boolean, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from jobradar.db.base import Base, TimestampMixin

if TYPE_CHECKING:
    from jobradar.models.cv import CV


class User(TimestampMixin, Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(320), unique=True)
    full_name: Mapped[str] = mapped_column(String(200))
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")

    cvs: Mapped[list["CV"]] = relationship(
        back_populates="user", cascade="all, delete-orphan", passive_deletes=True
    )
