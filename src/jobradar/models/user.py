from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, DateTime, Integer, String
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
    # The project owner (logged in with the admin token): the only one who sees offers
    # scraped from job portals (see jobradar.visibility).
    is_owner: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    # Set only for guests (anonymous visitors who uploaded their own CV): the account and all
    # its data are deleted after this moment (GDPR: we keep guest CVs for 24 h at most).
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    # Daily report: offers matching at least this percent; None = JOBRADAR_REPORT_MIN_MATCH.
    report_min_match: Mapped[int | None] = mapped_column(Integer)

    @property
    def is_guest(self) -> bool:
        return self.expires_at is not None

    cvs: Mapped[list["CV"]] = relationship(
        back_populates="user", cascade="all, delete-orphan", passive_deletes=True
    )
