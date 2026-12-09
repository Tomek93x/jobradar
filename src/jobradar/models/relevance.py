import enum
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, SmallInteger, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from jobradar.db.base import Base


class Relevance(enum.IntEnum):
    """Manual judgement of a CV-offer pair; the value is the nDCG gain."""

    NO = 0  # nie pasuje
    PARTIAL = 1  # częściowo
    YES = 2  # pasuje


class RelevanceLabel(Base):
    """A human relevance label for a CV-offer pair, used by `jobradar eval`."""

    __tablename__ = "relevance_labels"
    __table_args__ = (
        UniqueConstraint("cv_id", "offer_id"),
        CheckConstraint("label BETWEEN 0 AND 2", name="label_range"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    cv_id: Mapped[int] = mapped_column(ForeignKey("cvs.id", ondelete="CASCADE"), index=True)
    offer_id: Mapped[int] = mapped_column(
        ForeignKey("job_offers.id", ondelete="CASCADE"), index=True
    )
    label: Mapped[int] = mapped_column(SmallInteger)
    labelled_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
