"""NBP exchange rates: parsing, the daily cache in the database, and salaries in PLN."""

import json
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from jobradar.models import ExchangeRate
from jobradar.repositories.offer_browse import OfferFilters, OfferSort, browse_offers
from jobradar.services.fx import (
    NBP_TABLE_A_URL,
    ExchangeRateError,
    RefreshStatus,
    latest_rates,
    parse_table_a,
    refresh_exchange_rates,
    to_pln,
)
from jobradar.web.templating import format_salary_pln
from tests.conftest import login_as
from tests.factories import make_company, make_offer, make_user_with_cv

TABLE_A = json.loads(
    (Path(__file__).parent / "fixtures" / "nbp" / "table_a.json").read_text(encoding="utf-8")
)
# 2026-12-08 13:00 in Warsaw: the recorded table is from that day.
NOW = datetime(2026, 12, 8, 12, 0, tzinfo=UTC)


def nbp_client(handler: object) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))  # type: ignore[arg-type]


class Nbp:
    """Fake NBP API counting requests; `fail=True` answers 503."""

    def __init__(self, payload: object = TABLE_A, *, fail: bool = False) -> None:
        self.payload, self.fail, self.requests = payload, fail, 0

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests += 1
        assert str(request.url) == NBP_TABLE_A_URL
        if self.fail:
            return httpx.Response(503)
        return httpx.Response(200, json=self.payload)


def test_parse_recorded_table_a() -> None:
    table = parse_table_a(TABLE_A)
    assert table.effective_date == date(2026, 12, 8)
    assert table.rates["EUR"] == Decimal("4.4382")
    assert table.rates["JPY"] == Decimal("0.025478")  # precise, never float


@pytest.mark.parametrize(
    "payload",
    [
        [],
        {"rates": []},
        [{"effectiveDate": "yesterday", "rates": []}],
        [{"effectiveDate": "2026-12-08", "rates": []}],
        [{"effectiveDate": "2026-12-08", "rates": [{"code": "EUR", "mid": "x"}]}],
    ],
)
def test_parse_rejects_unexpected_payloads(payload: object) -> None:
    with pytest.raises(ExchangeRateError):
        parse_table_a(payload)


def test_to_pln() -> None:
    rates = {"EUR": Decimal("4.4382")}
    assert to_pln(5000, "EUR", rates) == 22191
    assert to_pln(5000, "eur", rates) == 22191
    assert to_pln(5000, "PLN", rates) == 5000
    assert to_pln(5000, None, rates) == 5000  # Polish offers without a currency
    assert to_pln(5000, "USD", rates) is None  # no rate yet: unknown, not guessed
    assert to_pln(None, "EUR", rates) is None


async def test_refresh_stores_table_and_caches_it_for_the_day(db_session: AsyncSession) -> None:
    nbp = Nbp()
    async with nbp_client(nbp) as client:
        assert await refresh_exchange_rates(db_session, client, NOW) is RefreshStatus.FETCHED
        later = NOW + timedelta(hours=8)
        assert await refresh_exchange_rates(db_session, client, later) is RefreshStatus.CACHED
    assert nbp.requests == 1
    assert (await latest_rates(db_session))["USD"] == Decimal("4.0913")


async def test_refresh_does_not_hammer_nbp_before_the_new_table(db_session: AsyncSession) -> None:
    nbp = Nbp()
    async with nbp_client(nbp) as client:
        await refresh_exchange_rates(db_session, client, NOW)
        # Next morning (no new table yet): asked once, then not again within 3 hours.
        morning = NOW + timedelta(hours=20)
        assert await refresh_exchange_rates(db_session, client, morning) is RefreshStatus.FETCHED
        soon = morning + timedelta(hours=1)
        assert await refresh_exchange_rates(db_session, client, soon) is RefreshStatus.CACHED
    assert nbp.requests == 2
    count = len((await db_session.execute(select(ExchangeRate))).all())
    assert count == len(TABLE_A[0]["rates"])  # same effective date: updated, not duplicated


async def test_failed_refresh_keeps_the_last_known_rates(db_session: AsyncSession) -> None:
    db_session.add(
        ExchangeRate(
            currency="EUR",
            effective_date=date(2026, 12, 4),
            rate_pln=4.3,
            fetched_at=NOW - timedelta(days=4),
        )
    )
    await db_session.flush()
    async with nbp_client(Nbp(fail=True)) as client:
        assert await refresh_exchange_rates(db_session, client, NOW) is RefreshStatus.FAILED
    assert await latest_rates(db_session) == {"EUR": Decimal("4.300000")}


async def test_latest_rates_use_the_newest_table(db_session: AsyncSession) -> None:
    db_session.add_all(
        [
            ExchangeRate(currency="EUR", effective_date=date(2026, 12, 4), rate_pln=4.3),
            ExchangeRate(currency="EUR", effective_date=date(2026, 12, 7), rate_pln=4.4),
            ExchangeRate(currency="USD", effective_date=date(2026, 12, 1), rate_pln=4.0),
        ]
    )
    await db_session.flush()
    assert await latest_rates(db_session) == {"EUR": Decimal("4.4"), "USD": Decimal("4.0")}


def test_format_salary_pln() -> None:
    rates = {"EUR": Decimal("4.4382")}
    assert (
        format_salary_pln(5000, 6000, "EUR", rates)
        == "\u2248\u00a022\u00a0191\u201326\u00a0629 PLN"
    )
    assert format_salary_pln(None, 6000, "EUR", rates) == "\u2248\u00a0do 26\u00a0629 PLN"
    assert format_salary_pln(5000, 6000, "PLN", rates) is None  # already in PLN
    assert format_salary_pln(5000, 6000, "USD", rates) is None  # no rate: original only


# --- filter and sort in PLN ---


async def salaried(
    session: AsyncSession, title: str, low: int | None, high: int | None, currency: str | None
) -> None:
    offer = await make_offer(
        session, await make_company(session, name=f"Firma {title}"), title=title
    )
    offer.salary_min, offer.salary_max, offer.salary_currency = low, high, currency
    offer.created_at = NOW - timedelta(minutes=len(title))  # deterministic "newest" order
    await session.flush()


async def salary_catalogue(session: AsyncSession) -> None:
    session.add_all(
        [
            ExchangeRate(currency="EUR", effective_date=date(2026, 12, 8), rate_pln=4.4382),
            ExchangeRate(currency="EUR", effective_date=date(2026, 12, 1), rate_pln=9.0),  # old
        ]
    )
    await salaried(session, "Euro", 4000, 6000, "EUR")  # top 26 629 PLN
    await salaried(session, "Zloty", 15000, 25000, "PLN")
    await salaried(session, "No currency", 20000, None, None)  # treated as PLN
    await salaried(session, "Dollars", 9000, 10000, "USD")  # no USD rate: unknown in PLN
    await salaried(session, "Unpaid", None, None, None)


async def test_salary_filter_compares_in_pln(db_session: AsyncSession) -> None:
    await salary_catalogue(db_session)
    found, _ = await browse_offers(
        db_session, OfferFilters(salary_from=25000), NOW, limit=10, private=True
    )
    assert sorted(o.title for o in found) == ["Euro", "Zloty"]  # 6 000 EUR passes, 10 000 USD not
    found, _ = await browse_offers(
        db_session, OfferFilters(salary_from=26700), NOW, limit=10, private=True
    )
    assert found == []  # converted with the newest rate (4.4382), not the old 9.0


async def test_sort_by_salary_in_pln(db_session: AsyncSession) -> None:
    await salary_catalogue(db_session)
    found, total = await browse_offers(
        db_session, OfferFilters(), NOW, limit=10, sort=OfferSort.SALARY, private=True
    )
    # unknown amounts (no salary, no rate) last, newest first among them
    assert [o.title for o in found] == ["Euro", "Zloty", "No currency", "Unpaid", "Dollars"]
    assert total == 5


async def test_offers_page_shows_original_and_pln(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await salary_catalogue(db_session)
    cv = await make_user_with_cv(db_session)
    login_as(client, cv.user_id)

    html = (await client.get("/app/offers?source=&sort=salary&salary_from=20000")).text

    assert "4\u00a0000\u20136\u00a0000 EUR" in html
    assert "\u2248\u00a017\u00a0753\u201326\u00a0629 PLN" in html
    assert html.index("Euro") < html.index("Zloty")
    assert 'value="salary" selected' in html


# --- worker and CLI ---


async def test_worker_refreshes_rates_daily_and_at_startup(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    from contextlib import asynccontextmanager

    from jobradar import worker
    from jobradar.cli import build_parser
    from jobradar.services import fx

    job = next(
        j for j in worker.WorkerSettings.cron_jobs if j.name == "cron:refresh_exchange_rates"
    )
    assert job.run_at_startup and job.unique and job.hour == {11, 15}

    nbp = Nbp()
    monkeypatch.setattr(fx, "nbp_client", lambda _settings: nbp_client(nbp))

    @asynccontextmanager
    async def sessionmaker():  # type: ignore[no-untyped-def]
        yield db_session

    assert await worker.refresh_exchange_rates({"sessionmaker": sessionmaker}) == "fetched"
    assert nbp.requests == 1 and "EUR" in await latest_rates(db_session)
    assert build_parser().parse_args(["rates"]).command == "rates"
