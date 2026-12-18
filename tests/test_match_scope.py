"""Matches page: "only real offers / all" toggle; real offers by default locally."""

import pytest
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
    real.source = "arbeitnow"  # a real offer from an official API: public
    await session.flush()
    return cv.id, demo.id, real.id


async def test_real_only_skips_demo_offers(db_session: AsyncSession) -> None:
    cv_id, demo_id, real_id = await setup(db_session)

    everything = await top_offers_for_cv(db_session, cv_id, 10, private=True)
    real = await top_offers_for_cv(db_session, cv_id, 10, real_only=True, private=True)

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
    assert "Arbeitnow" in html  # source tag on the card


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


async def demo_only(session: AsyncSession, *, real_without_vector: bool = False) -> int:
    """A CV and a demo offer; optionally a real offer whose embedding is not computed yet."""
    cv = await make_user_with_cv(session)
    cv.embedding = vector(1.0)
    company = await make_company(session)
    await make_offer(session, company, title="Demo Python Dev", embedding=vector(1.0))
    if real_without_vector:
        real = await make_offer(session, company, title="Real Python Dev")
        real.source = "arbeitnow"
    await session.flush()
    return cv.id


@pytest.mark.parametrize("real_without_vector", [False, True])
async def test_production_hides_the_real_toggle_until_real_offers_can_be_matched(
    client: AsyncClient, db_session: AsyncSession, real_without_vector: bool
) -> None:
    cv_id = await demo_only(db_session, real_without_vector=real_without_vector)
    cv = await db_session.get(CV, cv_id)
    assert cv is not None
    login_as(client, cv.user_id)

    pages = [f"/app/cvs/{cv_id}", f"/app/cvs/{cv_id}/gaps", f"/app/cvs/{cv_id}/labels",
             "/app/market", "/app/offers"]  # fmt: skip
    for page in pages:
        response = await client.get(page)
        assert response.status_code == 200, page
        assert "Tylko prawdziwe" not in response.text, page
        assert "tylko prawdziwe</option>" not in response.text, page
    assert "Demo Python Dev" in (await client.get(f"/app/cvs/{cv_id}")).text


async def test_toggle_appears_once_a_real_offer_has_its_vector(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    html = await open_matches(client, db_session)  # production; the real offer has a vector
    assert "Tylko prawdziwe oferty" in html
    offers_page = (await client.get("/app/offers")).text
    assert "tylko prawdziwe</option>" in offers_page


async def test_public_demo_explains_missing_real_offers_without_cli_hints(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    cv_id = await demo_only(db_session)
    cv = await db_session.get(CV, cv_id)
    assert cv is not None
    login_as(client, cv.user_id)

    html = (await client.get(f"/app/cvs/{cv_id}?offers=real")).text

    assert "Prawdziwe oferty jeszcze się wczytują" in html and "?offers=all" in html
    assert "jobradar fetch" not in html and "<code>" not in html
    assert "Tylko prawdziwe oferty" in html  # selected explicitly, so the toggle stays
