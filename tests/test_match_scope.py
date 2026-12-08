"""Matches page: "only real offers / all" toggle; real offers by default locally."""

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from jobradar.config import Settings
from jobradar.models import CV
from jobradar.repositories.matching import top_offers_for_cv
from tests.conftest import login_as
from tests.factories import make_company, make_offer, make_user_with_cv

DIM = 1024


def vector(*head: float) -> list[float]:
    return [*head, *([0.0] * (DIM - len(head)))]


async def setup(session: AsyncSession) -> tuple[int, int, int]:
    """A CV, a demo offer identical to it and a real (fetched) offer a bit further away."""
    cv = await make_user_with_cv(session)
    cv.embedding = vector(1.0)
    company = await make_company(session)
    demo = await make_offer(session, company, title="Demo Python Dev", embedding=vector(1.0))
    real = await make_offer(session, company, title="Real Python Dev", embedding=vector(0.6, 0.8))
    real.source = "nofluffjobs"
    await session.flush()
    return cv.id, demo.id, real.id


async def test_real_only_skips_demo_offers(db_session: AsyncSession) -> None:
    cv_id, demo_id, real_id = await setup(db_session)

    everything = await top_offers_for_cv(db_session, cv_id, 10)
    real = await top_offers_for_cv(db_session, cv_id, 10, real_only=True)

    assert [o.id for o, _ in everything] == [demo_id, real_id]  # demo wins on similarity
    assert [o.id for o, _ in real] == [real_id]


async def open_matches(client: AsyncClient, session: AsyncSession, query: str = "") -> str:
    cv_id, _, _ = await setup(session)
    cv = await session.get(CV, cv_id)
    assert cv is not None
    login_as(client, cv.user_id)
    return (await client.get(f"/app/cvs/{cv_id}{query}")).text


async def test_local_default_shows_only_real_offers(
    client: AsyncClient, db_session: AsyncSession, app_settings: Settings
) -> None:
    app_settings.environment = "local"
    html = await open_matches(client, db_session)
    assert "Real Python Dev" in html and "Demo Python Dev" not in html
    assert '?offers=real" aria-current="true"' in html
    assert "No Fluff Jobs" in html  # source tag on the card


async def test_production_default_shows_all_and_toggle_switches(
    client: AsyncClient, db_session: AsyncSession, app_settings: Settings
) -> None:
    html = await open_matches(client, db_session)  # test settings: production
    assert "Real Python Dev" in html and "Demo Python Dev" in html
    assert "oferta demo" in html and '?offers=all" aria-current="true"' in html


async def test_toggle_parameter_overrides_the_default(
    client: AsyncClient, db_session: AsyncSession, app_settings: Settings
) -> None:
    app_settings.environment = "local"
    html = await open_matches(client, db_session, "?offers=all")
    assert "Demo Python Dev" in html and '?offers=all" aria-current="true"' in html


async def test_no_real_offers_explains_how_to_get_them(
    client: AsyncClient, db_session: AsyncSession, app_settings: Settings
) -> None:
    app_settings.environment = "local"
    cv = await make_user_with_cv(db_session)
    cv.embedding = vector(1.0)
    await make_offer(db_session, await make_company(db_session), embedding=vector(1.0))
    await db_session.flush()
    login_as(client, cv.user_id)

    html = (await client.get(f"/app/cvs/{cv.id}")).text

    assert "Nie ma jeszcze prawdziwych ofert" in html and "?offers=all" in html


async def test_unknown_scope_is_rejected(client: AsyncClient, db_session: AsyncSession) -> None:
    cv = await make_user_with_cv(db_session)
    login_as(client, cv.user_id)
    assert (await client.get(f"/app/cvs/{cv.id}?offers=everything")).status_code == 422
