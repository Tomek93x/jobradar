from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, ForeignKey, String, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from jobradar.db.base import Base


class InterviewPrepResult(Base):
    """LLM interview questions for one CV-offer pair, cached by the hash of their inputs."""

    __tablename__ = "interview_preps"
    __table_args__ = (UniqueConstraint("cv_id", "offer_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    # CASCADE: deleting a guest's CV (GDPR) or the offer removes the questions too.
    cv_id: Mapped[int] = mapped_column(ForeignKey("cvs.id", ondelete="CASCADE"), index=True)
    offer_id: Mapped[int] = mapped_column(
        ForeignKey("job_offers.id", ondelete="CASCADE"), index=True
    )
    model: Mapped[str] = mapped_column(String(100))
    input_hash: Mapped[str] = mapped_column(String(64))
    # [{"question", "topic", "why", "hints": [...]}, ...] validated by InterviewPrep
    questions: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    gaps: Mapped[list[str]] = mapped_column(JSONB, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
