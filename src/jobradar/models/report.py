from datetime import date, datetime

from sqlalchemy import Date, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from jobradar.db.base import Base


class DailyReport(Base):
    """One user's daily report: new well-matching offers and tracker reminders."""

    __tablename__ = "daily_reports"
    __table_args__ = (UniqueConstraint("user_id", "report_date"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    report_date: Mapped[date] = mapped_column(Date)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    threshold: Mapped[int] = mapped_column(Integer)  # match percent used
    new_offers: Mapped[int] = mapped_column(Integer)
    reminders: Mapped[int] = mapped_column(Integer)
    # Comma-separated channels it went out on ("email,telegram"); "" = only stored here.
    delivered_via: Mapped[str] = mapped_column(String(100), default="", server_default="")
    delivery_errors: Mapped[str | None] = mapped_column(Text)
    html: Mapped[str] = mapped_column(Text)
