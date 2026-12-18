"""Offers fetched from job sources: description never shown (not even to the owner), links
shown, expired skipped. Portal offers are seen by the owner only (tests/test_private_offers.py).
"""

from datetime import UTC, datetime

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from jobradar.embeddings import FakeEmbeddingProvider
from jobradar.embeddings.indexing import embed_pending_cvs, embed_pending_offers
from jobradar.models import OfferLink
from tests.conftest import login_as
from tests.factories import make_company, make_offer, make_user_with_cv

SECRET_TEXT = "Pełny opis z portalu, który nie może wyciec."


async def fetched_offer(session: AsyncSession, **fields: object) -> int:
    offer = await make_offer(
        session, await make_company(session), title="Python Dev", description=SECRET_TEXT
    )
    offer.source = "nofluffjobs"
    offer.technologies = ["Python", "Django"]
    for name, value in fields.items():
        setattr(offer, name, value)
    session.add_all(
        [
            OfferLink(offer=offer, source="nofluffjobs", url="https://nofluffjobs.com/pl/job/a"),
            OfferLink(offer=offer, source="justjoinit", url="https://justjoin.it/job-offer/a"),
        ]
    )
    await session.flush()
    return offer.id


async def test_api_hides_description_of_fetched_offers(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    offer_id = await fetched_offer(db_session)
    owner = await make_user_with_cv(db_session, owner=True)
    login_as(client, owner.user_id)

    single = (await client.get(f"/offers/{offer_id}")).json()
    listing = (await client.get("/offers")).text

    assert single["description"] is None
    assert single["source"] == "nofluffjobs" and single["technologies"] == ["Python", "Django"]
    assert SECRET_TEXT not in listing


async def test_api_keeps_description_of_seed_offers(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    offer = await make_offer(db_session, await make_company(db_session), description="Seed text")
    body = (await client.get(f"/offers/{offer.id}")).json()
    assert body["description"] == "Seed text" and body["source"] == "manual"


async def test_offer_page_shows_links_but_not_description(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    offer_id = await fetched_offer(db_session)
    cv = await make_user_with_cv(db_session, owner=True)
    login_as(client, cv.user_id)

    html = (await client.get(f"/app/cvs/{cv.id}/offers/{offer_id}")).text

    assert SECRET_TEXT not in html
    assert "pełny opis jest dostępny w oryginale" in html
    assert 'href="https://nofluffjobs.com/pl/job/a"' in html and "Zobacz na No Fluff Jobs" in html
    assert "Zobacz na Just Join IT" in html
    assert "<li>Django</li>" in html


async def test_expired_offers_are_not_matched(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await fetched_offer(db_session, expired_at=datetime.now(UTC))
    cv = await make_user_with_cv(db_session, owner=True)  # sees portal offers, if active
    cv_id, user_id = cv.id, cv.user_id  # embedding expires the row
    provider = FakeEmbeddingProvider()
    await embed_pending_offers(db_session, provider)
    await embed_pending_cvs(db_session, provider)
    login_as(client, user_id)

    body = (await client.get(f"/cvs/{cv_id}/matches")).json()

    assert body["items"] == []
