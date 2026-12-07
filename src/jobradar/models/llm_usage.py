from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from jobradar.db.base import Base


class LlmUsage(Base):
    """One LLM call made for a user: the basis for per-user rate limiting and cost tracking.

    A row is inserted *before* the call (reserving quota) and deleted if the call fails.
    """

    __tablename__ = "llm_usage"
    __table_args__ = (Index("ix_llm_usage_quota_key_created_at", "quota_key", "created_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    # SET NULL: deleting a guest (and its CV) must not give its IP a fresh quota.
    user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    # Who the call is charged to: "user:<id>" for regular accounts, "ip:<address>" for the
    # shared demo account and guests (otherwise one visitor could exhaust the demo for
    # everyone); "cv-upload:ip:<address>" counts guest CV uploads (each costs an embedding).
    quota_key: Mapped[str] = mapped_column(String(100))
    model: Mapped[str] = mapped_column(String(100))
    input_tokens: Mapped[int | None] = mapped_column(Integer)
    output_tokens: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
