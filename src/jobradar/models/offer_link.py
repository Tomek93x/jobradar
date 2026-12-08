from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, ForeignKey, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from jobradar.db.base import Base

if TYPE_CHECKING:
    from jobradar.models.offer import JobOffer


class OfferLink(Base):
    """Where an offer is published: one row per portal URL (an offer may have several)."""

    __tablename__ = "offer_links"

    id: Mapped[int] = mapped_column(primary_key=True)
    offer_id: Mapped[int] = mapped_column(
        ForeignKey("job_offers.id", ondelete="CASCADE"), index=True
    )
    source: Mapped[str] = mapped_column(String(40))
    url: Mapped[str] = mapped_column(String(1000), unique=True)
    first_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    offer: Mapped["JobOffer"] = relationship(back_populates="links")
