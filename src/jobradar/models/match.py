from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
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
    # LLM assessment; all NULL until the pair has been scored.
    llm_score: Mapped[int | None] = mapped_column(Integer)
    llm_rationale: Mapped[str | None] = mapped_column(Text)
    llm_strengths: Mapped[list[str] | None] = mapped_column(JSONB)
    llm_gaps: Mapped[list[str] | None] = mapped_column(JSONB)
    # Model version that actually answered (aliases can be served by a newer model).
    llm_model: Mapped[str | None] = mapped_column(String(100))
    # Cache key: hash of prompt version, configured model, CV text and offer text.
    # A change to any of them invalidates the stored assessment.
    llm_input_hash: Mapped[str | None] = mapped_column(String(64))
    scored_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    cv: Mapped["CV"] = relationship(back_populates="matches")
    offer: Mapped["JobOffer"] = relationship(back_populates="matches")
