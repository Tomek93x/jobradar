"""The job sources panel: status per source, totals and run history."""

from datetime import UTC, datetime, timedelta

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from jobradar.config import Settings
from jobradar.models import FetchRun, OfferLink
from tests.conftest import login_as
from tests.factories import make_company, make_offer, make_user_with_cv


async def login(client: AsyncClient, session: AsyncSession) -> None:
    cv = await make_user_with_cv(session)
    login_as(client, cv.user_id)


async def test_panel_requires_login(client: AsyncClient) -> None:
    assert (await client.get("/app/sources")).status_code == 303


async def test_panel_shows_status_reasons_totals_and_history(
    client: AsyncClient, db_session: AsyncSession, app_settings: Settings
) -> None:
    app_settings.fetch_sources = "nofluffjobs,remotive"
    await login(client, db_session)
    now = datetime.now(UTC)
    company = await make_company(db_session)
    offer = await make_offer(db_session, company, title="Fetched")
    offer.source = "remotive"
    db_session.add_all(
        [
            OfferLink(offer=offer, source="remotive", url="https://remotive.com/job/1"),
            OfferLink(offer=offer, source="arbeitnow", url="https://www.arbeitnow.com/job/1"),
            FetchRun(source="remotive", started_at=now - timedelta(hours=1), status="ok",
                     requests=1, offers_seen=40, created=12, updated=3, linked=1, errors=0),
            FetchRun(source="nofluffjobs", started_at=now, status="stopped",
                     stop_reason="blokada: HTTP 429 z https://nofluffjobs.com/pl/backend",
                     disabled_until=now + timedelta(hours=5)),
            FetchRun(source="justjoinit", started_at=now, status="skipped",
                     stop_reason="Just Join IT: scrapery portali działają tylko przy "
                                 "JOBRADAR_ENVIRONMENT=local."),
        ]
    )  # fmt: skip
    await db_session.flush()

    html = (await client.get("/app/sources")).text

    assert "środowisko:" not in html  # test settings: production, no technical details
    assert "oferty na kilku portalach: 1" in html
    assert "12 / 3 / 1 / 0" in html  # remotive, last 7 days
    assert "wyłączone do" in html and "blokada: HTTP 429" in html
    assert "Cloudflare" in html  # reason why Pracuj.pl & co. are unavailable
    assert "tylko lokalnie, u autora projektu" in html  # scrapers are locked in production
    assert "JOBRADAR_ENVIRONMENT" not in html and "ADZUNA" not in html
    assert "Adzuna" in html and "wkrótce" in html  # waiting for its API keys
    assert html.count('class="run-stopped"') >= 1 and "zatrzymane" in html
    assert "run-skipped" not in html and "pominięte" not in html  # not shown to visitors


async def test_empty_history_explains_how_to_fetch(
    client: AsyncClient, db_session: AsyncSession, app_settings: Settings
) -> None:
    await login(client, db_session)
    public = (await client.get("/app/sources")).text
    assert "pobierane automatycznie co godzinę" in public and "<code>" not in public

    app_settings.environment = "local"  # the owner's machine: CLI hints and raw reasons
    local = (await client.get("/app/sources")).text
    assert "jobradar fetch --source NAZWA" in local
    assert "środowisko: <code>local</code>" in local and "JOBRADAR_ADZUNA_APP_ID" in local


async def test_owner_sees_skipped_runs_locally(
    client: AsyncClient, db_session: AsyncSession, app_settings: Settings
) -> None:
    app_settings.environment = "local"
    await login(client, db_session)
    db_session.add(
        FetchRun(source="adzuna", started_at=datetime.now(UTC), status="skipped",
                 stop_reason="Adzuna: ustaw JOBRADAR_ADZUNA_APP_ID")
    )  # fmt: skip
    await db_session.flush()

    html = (await client.get("/app/sources")).text

    assert 'class="run-skipped">pominięte' in html and "JOBRADAR_ADZUNA_APP_ID" in html
