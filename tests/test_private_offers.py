"""Offers scraped from portals are private to the owner; official API offers are public."""

from datetime import UTC, datetime, timedelta

from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from jobradar.config import Settings
from jobradar.models import CV, User
from jobradar.services.report import new_matching_offers
from jobradar.visibility import PRIVATE_SOURCES, sees_private_offers
from tests.conftest import TEST_ADMIN_TOKEN, login_as
from tests.factories import make_company, make_offer, make_user_with_cv, unit_vector

CV_TEXT = "Backend developer. " + "Python, FastAPI, PostgreSQL, Docker, Kubernetes. " * 8


async def offers(session: AsyncSession) -> dict[str, int]:
    """One active offer per source, all as close to the CV as possible."""
    company = await make_company(session)
    ids = {}
    for source in ("nofluffjobs", "justjoinit", "arbeitnow", "adzuna", "manual"):
        offer = await make_offer(
            session, company, title=f"Python {source}", embedding=unit_vector(0)
        )
        offer.source = source
        offer.technologies = ["Python"]
        ids[source] = offer.id
    await session.flush()
    return ids


async def user_with_cv(session: AsyncSession, *, owner: bool) -> CV:
    cv = await make_user_with_cv(
        session, "owner@example.com" if owner else "demo@example.com", owner=owner
    )
    cv.embedding = unit_vector(0)
    await session.flush()
    return cv


def test_private_sources_are_the_portal_scrapers() -> None:
    assert {"nofluffjobs", "justjoinit"} <= PRIVATE_SOURCES
    assert not {"arbeitnow", "adzuna", "remotive", "manual", "seed"} & PRIVATE_SOURCES


def test_who_sees_private_offers() -> None:
    production = Settings(_env_file=None, environment="production")
    owner = User(email="o@x", full_name="O", is_owner=True)
    demo = User(email="d@x", full_name="D", is_demo=True)
    assert sees_private_offers(owner, production)
    assert not sees_private_offers(demo, production) and not sees_private_offers(None, production)
    assert sees_private_offers(demo, Settings(_env_file=None, environment="local"))


# --- other users and anonymous visitors: only official APIs and demo offers ---


async def test_visitor_never_sees_portal_offers(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    ids = await offers(db_session)
    cv = await user_with_cv(db_session, owner=False)
    cv_id = cv.id
    login_as(client, cv.user_id)

    pages = {
        "matches": (await client.get(f"/app/cvs/{cv_id}?offers=all")).text,
        "real matches": (await client.get(f"/app/cvs/{cv_id}?offers=real")).text,
        "all offers": (await client.get("/app/offers?source=")).text,
        "search": (await client.get("/app/offers?source=&q=python")).text,
        "api matches": (await client.get(f"/cvs/{cv_id}/matches?limit=50")).text,
        "api offers": (await client.get("/offers?limit=100")).text,
    }

    for name, html in pages.items():
        assert "Python arbeitnow" in html and "Python adzuna" in html, name
        assert "Python nofluffjobs" not in html and "Python justjoinit" not in html, name
    assert "No Fluff Jobs" not in pages["all offers"]  # not even in the source filter
    for source in ("nofluffjobs", "justjoinit"):
        offer_id = ids[source]
        assert (await client.get(f"/app/cvs/{cv_id}/offers/{offer_id}")).status_code == 404
        assert (await client.get(f"/offers/{offer_id}")).status_code == 404
        assert (await client.post(f"/app/tracker/offers/{offer_id}")).status_code == 404
        assert (
            await client.post(f"/app/cvs/{cv_id}/offers/{offer_id}/assessment")
        ).status_code == 404


async def test_anonymous_api_lists_only_public_offers(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    ids = await offers(db_session)

    listed = (await client.get("/offers?limit=100")).json()

    assert {o["source"] for o in listed["items"]} == {"arbeitnow", "adzuna", "manual"}
    assert listed["total"] == 3
    assert (await client.get(f"/offers/{ids['nofluffjobs']}")).status_code == 404


async def test_admin_token_still_edits_portal_offers(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    ids = await offers(db_session)
    response = await client.patch(
        f"/offers/{ids['justjoinit']}",
        json={"title": "Python Developer (edited)"},
        headers={"Authorization": f"Bearer {TEST_ADMIN_TOKEN}"},
    )
    assert response.status_code == 200


async def test_daily_report_of_other_users_skips_portal_offers(db_session: AsyncSession) -> None:
    await offers(db_session)
    visitor = await user_with_cv(db_session, owner=False)
    owner = await user_with_cv(db_session, owner=True)
    since = datetime.now(UTC) - timedelta(days=1)
    settings = Settings(_env_file=None, similarity_scale_low=0.0, similarity_scale_high=1.0)

    seen = {}
    for name, cv, private in (("visitor", visitor, False), ("owner", owner, True)):
        found = await new_matching_offers(
            db_session, cv.user_id, since, 50, settings, private=private
        )
        seen[name] = {o.offer.source for o in found}

    assert seen["visitor"] == {"arbeitnow", "adzuna", "manual"}
    assert seen["owner"] == {"nofluffjobs", "justjoinit", "arbeitnow", "adzuna", "manual"}


# --- the owner ---


async def test_owner_sees_and_matches_portal_offers(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    ids = await offers(db_session)
    cv = await user_with_cv(db_session, owner=True)
    cv_id = cv.id
    login_as(client, cv.user_id)

    matches = (await client.get(f"/app/cvs/{cv_id}?offers=real")).text
    listing = (await client.get("/app/offers?source=")).text

    for html in (matches, listing):
        assert "Python nofluffjobs" in html and "Python justjoinit" in html
        assert "Python arbeitnow" in html
    offer_id = ids["nofluffjobs"]
    assert (await client.get(f"/app/cvs/{cv_id}/offers/{offer_id}")).status_code == 200
    assert (await client.get(f"/offers/{offer_id}")).status_code == 200


async def test_owner_logs_in_with_the_admin_token(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    form = await client.get("/owner/login")
    wrong = await client.post("/owner/login", data={"token": "guess"})

    assert form.status_code == 200 and 'type="password"' in form.text
    assert wrong.status_code == 403 and "Nieprawidłowy token" in wrong.text
    assert await db_session.scalar(select(func.count()).where(User.is_owner)) == 0

    ok = await client.post("/owner/login", data={"token": TEST_ADMIN_TOKEN})
    again = await client.post("/owner/login", data={"token": TEST_ADMIN_TOKEN})

    assert ok.status_code == again.status_code == 303
    owners = (await db_session.scalars(select(User).where(User.is_owner))).all()
    assert len(owners) == 1 and owners[0].expires_at is None  # one permanent account
    dashboard = await client.get("/app")
    assert "właściciel" in dashboard.text


async def test_owner_login_is_off_without_an_admin_token(
    client: AsyncClient, app_settings: Settings
) -> None:
    app_settings.admin_api_token = None
    assert (await client.get("/owner/login")).status_code == 404
    assert (await client.post("/owner/login", data={"token": "x"})).status_code == 404


async def test_owner_cv_is_permanent_and_replaced_on_upload(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await client.post("/owner/login", data={"token": TEST_ADMIN_TOKEN})

    first = await client.post("/cv", data={"text": CV_TEXT, "consent": "true"})
    second = await client.post("/cv", data={"text": "Data engineer. " + CV_TEXT, "consent": "true"})

    assert first.status_code == second.status_code == 303
    owner = await db_session.scalar(select(User).where(User.is_owner))
    assert owner is not None and owner.expires_at is None  # not turned into a guest
    cvs = (await db_session.scalars(select(CV).where(CV.user_id == owner.id))).all()
    assert len(cvs) == 1 and cvs[0].content.startswith("Data engineer.")
    assert await db_session.scalar(select(func.count()).select_from(User)) == 1  # no guest
