from datetime import datetime

from sqlalchemy import DateTime, String, func
from sqlalchemy.orm import Mapped, mapped_column

from jobradar.db.base import Base


class TechAlias(Base):
    """Cache of LLM answers: an offer tag unknown to the dictionary -> canonical technology.

    `canonical` NULL means "not a technology"; either way the LLM is never asked again.
    """

    __tablename__ = "tech_aliases"

    raw: Mapped[str] = mapped_column(String(100), primary_key=True)  # lowercased tag
    canonical: Mapped[str | None] = mapped_column(String(100))
    model: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
