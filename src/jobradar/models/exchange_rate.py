from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Date, DateTime, Numeric, String, func
from sqlalchemy.orm import Mapped, mapped_column

from jobradar.db.base import Base


class ExchangeRate(Base):
    """NBP average exchange rate (table A): how many PLN one unit of `currency` costs."""

    __tablename__ = "exchange_rates"

    currency: Mapped[str] = mapped_column(String(3), primary_key=True)
    effective_date: Mapped[date] = mapped_column(Date, primary_key=True)
    rate_pln: Mapped[Decimal] = mapped_column(Numeric(12, 6))
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
