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


async def panel_data(session: AsyncSession) -> None:
    now = datetime.now(UTC)
    company = await make_company(session)
    offer = await make_offer(session, company, title="Fetched")
    offer.source = "remotive"
    private = await make_offer(session, company, title="Scraped")
    private.source = "nofluffjobs"
    session.add_all(
        [
            OfferLink(offer=offer, source="remotive", url="https://remotive.com/job/1"),
            OfferLink(offer=offer, source="arbeitnow", url="https://www.arbeitnow.com/job/1"),
            FetchRun(source="remotive", started_at=now - timedelta(hours=1), status="ok",
                     requests=1, offers_seen=40, created=12, updated=3, linked=1, errors=0),
            FetchRun(source="nofluffjobs", started_at=now, status="stopped",
                     stop_reason="blokada: HTTP 429 z https://nofluffjobs.com/pl/Python",
                     disabled_until=now + timedelta(hours=5)),
            FetchRun(source="justjoinit", started_at=now - timedelta(hours=2), status="ok",
                     requests=20, offers_seen=30, created=7, updated=0, linked=0, errors=0),
        ]
    )  # fmt: skip
    await session.flush()


async def test_visitors_see_portals_as_private(
    client: AsyncClient, db_session: AsyncSession, app_settings: Settings
) -> None:
    app_settings.fetch_sources = "nofluffjobs,justjoinit,remotive"
    await login(client, db_session)  # the demo account
    await panel_data(db_session)

    html = (await client.get("/app/sources")).text

    assert "środowisko:" not in html  # test settings: production, no technical details
    assert html.count('<span class="badge">prywatne</span>') == 2  # No Fluff Jobs, Just Join IT
    assert "blokada: HTTP 429" not in html and "wyłączone do" not in html
    assert "7 / 0 / 0 / 0" not in html  # no counts of the private sources
    assert "oferty na kilku portalach" not in html
    assert "12 / 3 / 1 / 0" in html  # remotive, last 7 days
    assert "tylko lokalnie" not in html and "u autora projektu" not in html
    assert "Cloudflare" in html  # reason why Pracuj.pl & co. are unavailable
    assert "JOBRADAR_ENVIRONMENT" not in html and "ADZUNA" not in html
    assert "Adzuna" in html and "wkrótce" in html  # waiting for its API keys
    assert "run-stopped" not in html  # the portal runs are left out of the history
    assert html.count("<td>Remotive</td>") == 1


async def test_owner_sees_portal_statistics(
    client: AsyncClient, db_session: AsyncSession, app_settings: Settings
) -> None:
    app_settings.fetch_sources = "nofluffjobs,justjoinit,remotive"
    owner = await make_user_with_cv(db_session, owner=True)
    login_as(client, owner.user_id)
    await panel_data(db_session)

    html = (await client.get("/app/sources")).text

    assert "prywatne</span>" not in html
    assert "wyłączone do" in html and "blokada: HTTP 429" in html
    assert "7 / 0 / 0 / 0" in html and "1 / 0" in html  # Just Join IT runs, No Fluff Jobs offers
    assert "oferty na kilku portalach: 1" in html
    assert html.count('class="run-stopped"') >= 1 and "zatrzymane" in html
    assert "tylko lokalnie" not in html


async def test_skipped_runs_are_hidden_from_visitors(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await login(client, db_session)
    db_session.add(
        FetchRun(source="remotive", started_at=datetime.now(UTC), status="skipped",
                 stop_reason="za wcześnie od poprzedniego uruchomienia")
    )  # fmt: skip
    await db_session.flush()

    html = (await client.get("/app/sources")).text

    assert "run-skipped" not in html and "pominięte" not in html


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
