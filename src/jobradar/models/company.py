from typing import TYPE_CHECKING

from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from jobradar.db.base import Base, TimestampMixin

if TYPE_CHECKING:
    from jobradar.models.offer import JobOffer


class Company(TimestampMixin, Base):
    __tablename__ = "companies"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200), unique=True)
    website: Mapped[str | None] = mapped_column(String(500))

    offers: Mapped[list["JobOffer"]] = relationship(back_populates="company")
