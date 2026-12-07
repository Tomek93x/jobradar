from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, Float, ForeignKey, Integer, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from jobradar.db.base import Base, TimestampMixin

if TYPE_CHECKING:
    from jobradar.models.cv import CV
    from jobradar.models.offer import JobOffer


class MatchResult(TimestampMixin, Base):
    """Result of matching one CV against one offer: vector similarity + optional LLM verdict."""

    __tablename__ = "match_results"
    __table_args__ = (
        UniqueConstraint("cv_id", "offer_id"),
        CheckConstraint("llm_score IS NULL OR llm_score BETWEEN 0 AND 100", name="llm_score_range"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    cv_id: Mapped[int] = mapped_column(ForeignKey("cvs.id", ondelete="CASCADE"), index=True)
    offer_id: Mapped[int] = mapped_column(
        ForeignKey("job_offers.id", ondelete="CASCADE"), index=True
    )
    # Cosine similarity from pgvector (1 - cosine distance).
    similarity: Mapped[float] = mapped_column(Float)
    llm_score: Mapped[int | None] = mapped_column(Integer)
    llm_rationale: Mapped[str | None] = mapped_column(Text)

    cv: Mapped["CV"] = relationship(back_populates="matches")
    offer: Mapped["JobOffer"] = relationship(back_populates="matches")
