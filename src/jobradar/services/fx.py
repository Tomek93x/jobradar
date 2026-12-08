"""Salaries in PLN: NBP average exchange rates (table A), cached daily in the database.

The NBP publishes table A on working days around noon (Warsaw time). Rates are stored per
effective date; conversions always use the newest stored rate of a currency, so when the NBP
is unreachable (or on weekends) the last known rate is the fallback.
"""

import logging
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from typing import Any
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy import ColumnElement, SQLColumnExpression, Subquery, case, func, or_, select
from sqlalchemy.dialects.postgresql import distinct_on, insert
from sqlalchemy.ext.asyncio import AsyncSession

from jobradar.config import Settings
from jobradar.models import ExchangeRate
from jobradar.sources.http import user_agent

logger = logging.getLogger(__name__)

NBP_TABLE_A_URL = "https://api.nbp.pl/api/exchangerates/tables/A/?format=json"
PLN = "PLN"
WARSAW = ZoneInfo("Europe/Warsaw")
# Do not ask the NBP again sooner than this when today's table is not out yet (weekends,
# holidays, worker restarts).
MIN_REFETCH_INTERVAL = timedelta(hours=3)


class ExchangeRateError(Exception):
    """The NBP response could not be fetched or understood."""


class RefreshStatus(StrEnum):
    FETCHED = "fetched"
    CACHED = "cached"  # today's table is already stored, or we asked recently
    FAILED = "failed"  # NBP unreachable: the last stored rates stay in use


@dataclass(frozen=True)
class RateTable:
    effective_date: date
    rates: dict[str, Decimal]


def parse_table_a(payload: Any) -> RateTable:
    """Parse `GET /api/exchangerates/tables/A/?format=json` (a one-element list)."""
    try:
        table = payload[0]
        effective = date.fromisoformat(table["effectiveDate"])
        rates = {
            str(row["code"]).upper(): Decimal(str(row["mid"]))
            for row in table["rates"]
            if len(str(row["code"])) == 3 and Decimal(str(row["mid"])) > 0
        }
    except (KeyError, IndexError, TypeError, ValueError, InvalidOperation) as exc:
        raise ExchangeRateError(f"unexpected NBP response: {exc!r}") from exc
    if not rates:
        raise ExchangeRateError("NBP table A without rates")
    return RateTable(effective, rates)


async def fetch_table_a(client: httpx.AsyncClient) -> RateTable:
    try:
        response = await client.get(NBP_TABLE_A_URL, headers={"Accept": "application/json"})
        response.raise_for_status()
        return parse_table_a(response.json())
    except (httpx.HTTPError, ValueError) as exc:
        raise ExchangeRateError(f"NBP request failed: {exc!r}") from exc


async def refresh_exchange_rates(
    session: AsyncSession, client: httpx.AsyncClient, now: datetime
) -> RefreshStatus:
    """Store today's table A unless it is already cached; keep the old rates on failure."""
    newest_date, last_fetch = (
        await session.execute(
            select(func.max(ExchangeRate.effective_date), func.max(ExchangeRate.fetched_at))
        )
    ).one()
    today = now.astimezone(WARSAW).date()
    if newest_date == today or (last_fetch and now - last_fetch < MIN_REFETCH_INTERVAL):
        return RefreshStatus.CACHED
    try:
        table = await fetch_table_a(client)
    except ExchangeRateError as exc:
        logger.warning("NBP exchange rates not refreshed, using the last known: %s", exc)
        return RefreshStatus.FAILED
    rows = [
        {"currency": code, "effective_date": table.effective_date, "rate_pln": rate,
         "fetched_at": now}
        for code, rate in table.rates.items()
    ]  # fmt: skip
    stmt = insert(ExchangeRate).values(rows)
    await session.execute(
        stmt.on_conflict_do_update(
            index_elements=[ExchangeRate.currency, ExchangeRate.effective_date],
            set_={"rate_pln": stmt.excluded.rate_pln, "fetched_at": stmt.excluded.fetched_at},
        )
    )
    await session.commit()
    logger.info("NBP table A of %s stored (%d currencies)", table.effective_date, len(rows))
    return RefreshStatus.FETCHED


def nbp_client(settings: Settings) -> httpx.AsyncClient:
    """The NBP API is official and public (allowed in production too): honest User-Agent."""
    return httpx.AsyncClient(
        headers={"User-Agent": user_agent(settings.fetch_contact)}, timeout=15.0
    )


async def refresh_from_nbp(session: AsyncSession, settings: Settings) -> RefreshStatus:
    async with nbp_client(settings) as client:
        return await refresh_exchange_rates(session, client, datetime.now(UTC))


def latest_rates_subquery() -> Subquery:
    """Newest stored rate per currency: columns `currency`, `rate_pln`."""
    return (
        select(ExchangeRate.currency, ExchangeRate.rate_pln)
        .ext(distinct_on(ExchangeRate.currency))
        .order_by(ExchangeRate.currency, ExchangeRate.effective_date.desc())
        .subquery("latest_rates")
    )


async def latest_rates(session: AsyncSession) -> dict[str, Decimal]:
    rates = latest_rates_subquery()
    rows = (await session.execute(select(rates.c.currency, rates.c.rate_pln))).all()
    return {currency: rate for currency, rate in rows}


def to_pln(amount: int | None, currency: str | None, rates: dict[str, Decimal]) -> int | None:
    """Amount in PLN; None when unknown. A missing currency means PLN (Polish offers)."""
    if amount is None:
        return None
    if currency is None or currency.upper() == PLN:
        return amount
    rate = rates.get(currency.upper())
    return None if rate is None else int((amount * rate).to_integral_value())


def pln_amount(
    amount: ColumnElement[Any], currency: SQLColumnExpression[Any], rate: ColumnElement[Any]
) -> ColumnElement[Any]:
    """SQL version of `to_pln` (rate comes from `latest_rates_subquery()`, outer-joined)."""
    return case(
        (or_(currency.is_(None), currency == PLN), amount),
        else_=func.round(amount * rate),
    )
