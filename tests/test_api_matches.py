from typing import Any

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from jobradar.embeddings import FakeEmbeddingProvider
from jobradar.embeddings.indexing import embed_pending_cvs, embed_pending_offers
from jobradar.models import CV, User
from jobradar.queue import EMBED_CVS
from tests.conftest import FakeJobQueue, QueryCounter, login_as
from tests.factories import make_company, make_offer, make_user_with_cv


async def embed_everything(session: AsyncSession) -> None:
    provider = FakeEmbeddingProvider()
    await embed_pending_offers(session, provider)
    await embed_pending_cvs(session, provider)


async def make_logged_in_cv(client: AsyncClient, session: AsyncSession) -> int:
    cv = await make_user_with_cv(session)
    login_as(client, cv.user_id)
    return cv.id


async def get_matches(client: AsyncClient, cv_id: int, **params: Any) -> dict[str, Any]:
    response = await client.get(f"/cvs/{cv_id}/matches", params=params)
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


async def test_matches_rank_most_similar_offers_first(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    cv_id = await make_logged_in_cv(client, db_session)  # "Python, FastAPI, PostgreSQL"
    company = await make_company(db_session)
    await make_offer(
        db_session, company, title="Unity Game Artist", description="3D animation, shaders, Maya."
    )
    await make_offer(
        db_session,
        company,
        title="Python Backend Developer",
        description="Python, FastAPI and PostgreSQL backend.",
    )
    await make_offer(
        db_session, company, title="Data Analyst", description="SQL reports, Python and Excel."
    )
    await embed_everything(db_session)

    body = await get_matches(client, cv_id)

    titles = [item["offer"]["title"] for item in body["items"]]
    similarities = [item["similarity"] for item in body["items"]]
    assert body["cv_id"] == cv_id
    assert titles[0] == "Python Backend Developer"
    assert titles[-1] == "Unity Game Artist"
    assert similarities == sorted(similarities, reverse=True)
    assert all(-1.0 <= s <= 1.0 for s in similarities)
    assert body["items"][0]["offer"]["company"]["name"] == "Acme"


async def test_matches_respect_limit_and_skip_offers_without_embedding(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    cv_id = await make_logged_in_cv(client, db_session)
    company = await make_company(db_session)
    for i in range(4):
        await make_offer(db_session, company, title=f"embedded {i}")
    await embed_everything(db_session)
    await make_offer(db_session, company, title="not embedded yet")

    all_matches = await get_matches(client, cv_id, limit=50)
    top_two = await get_matches(client, cv_id, limit=2)

    assert len(all_matches["items"]) == 4
    assert "not embedded yet" not in [i["offer"]["title"] for i in all_matches["items"]]
    assert top_two["items"] == all_matches["items"][:2]


async def test_matches_query_count_is_constant(
    client: AsyncClient, db_session: AsyncSession, query_counter: QueryCounter
) -> None:
    """No N+1: the number of SQL queries must not depend on how many offers are returned."""
    cv_id = await make_logged_in_cv(client, db_session)
    for i in range(12):
        # A distinct company per offer: a lazy load per row would show up as extra queries.
        await make_offer(db_session, await make_company(db_session, f"Company {i}"))
    await embed_everything(db_session)

    query_counts = []
    for limit in (1, 5, 12):
        db_session.expunge_all()  # nothing cached in the identity map
        query_counter.reset()
        body = await get_matches(client, cv_id, limit=limit)
        assert len(body["items"]) == limit
        assert len({item["offer"]["company"]["name"] for item in body["items"]}) == limit
        query_counts.append(len(query_counter.selects))

    # Session user + CV ownership + CV embedding state + offers joined with companies.
    assert query_counts == [4, 4, 4]


async def test_matches_for_unknown_cv_return_404(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await make_logged_in_cv(client, db_session)
    response = await client.get("/cvs/999999/matches")
    assert response.status_code == 404


async def test_matches_require_login(client: AsyncClient, db_session: AsyncSession) -> None:
    cv = await make_user_with_cv(db_session)
    assert (await client.get(f"/cvs/{cv.id}/matches")).status_code == 401


async def test_matches_of_another_users_cv_are_hidden(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await make_logged_in_cv(client, db_session)
    other = CV(user=User(email="o@example.com", full_name="O"), title="Other", content="x")
    db_session.add(other)
    await db_session.flush()

    assert (await client.get(f"/cvs/{other.id}/matches")).status_code == 404
    assert (await client.post(f"/cvs/{other.id}/matches/assessments")).status_code == 404


async def test_matches_for_cv_without_embedding_return_409_and_enqueue(
    client: AsyncClient, db_session: AsyncSession, job_queue: FakeJobQueue
) -> None:
    cv = await make_user_with_cv(db_session)
    login_as(client, cv.user_id)

    response = await client.get(f"/cvs/{cv.id}/matches")

    assert response.status_code == 409
    assert job_queue.jobs == [(EMBED_CVS, ([cv.id],))]


async def test_matches_validate_limit(client: AsyncClient, db_session: AsyncSession) -> None:
    cv: CV = await make_user_with_cv(db_session)
    login_as(client, cv.user_id)
    assert (await client.get(f"/cvs/{cv.id}/matches", params={"limit": 0})).status_code == 422
    assert (await client.get(f"/cvs/{cv.id}/matches", params={"limit": 51})).status_code == 422
