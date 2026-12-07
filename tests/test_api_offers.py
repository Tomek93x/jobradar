from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from jobradar.models import Company, JobOffer
from jobradar.queue import EMBED_OFFERS
from tests.conftest import TEST_ADMIN_TOKEN, FakeJobQueue, login_as
from tests.factories import make_company, make_user_with_cv, unit_vector


@pytest.fixture
def client(client: AsyncClient) -> AsyncClient:
    """Offer writes require the admin token; reads are public."""
    client.headers["Authorization"] = f"Bearer {TEST_ADMIN_TOKEN}"
    return client


def offer_payload(company: Company, **overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "company_id": company.id,
        "title": "Senior Python Developer",
        "description": "FastAPI, PostgreSQL, pgvector.",
        "location": "Warszawa",
        "work_mode": "hybrid",
        "seniority": "senior",
        "salary_min": 20000,
        "salary_max": 28000,
        "salary_currency": "PLN",
        "source_url": "https://jobs.example/offers/1",
        "published_at": "2026-12-01T10:00:00Z",
    }
    payload.update(overrides)
    return payload


async def create(client: AsyncClient, company: Company, **overrides: Any) -> dict[str, Any]:
    response = await client.post("/offers", json=offer_payload(company, **overrides))
    assert response.status_code == 201, response.text
    body: dict[str, Any] = response.json()
    return body


# --- create ---


async def test_create_offer(client: AsyncClient, db_session: AsyncSession) -> None:
    company = await make_company(db_session)

    body = await create(client, company)

    assert body["id"] > 0
    assert body["company"] == {"id": company.id, "name": "Acme", "website": "https://acme.example"}
    assert body["title"] == "Senior Python Developer"
    assert body["work_mode"] == "hybrid"
    assert body["source_url"] == "https://jobs.example/offers/1"
    assert body["published_at"].startswith("2026-12-01T10:00:00")
    assert "embedding" not in body


async def test_create_offer_minimal_payload(client: AsyncClient, db_session: AsyncSession) -> None:
    company = await make_company(db_session)
    payload = {"company_id": company.id, "title": "Dev", "description": "x", "work_mode": "remote"}

    response = await client.post("/offers", json=payload)

    assert response.status_code == 201
    assert response.json()["salary_min"] is None


async def test_create_offer_for_unknown_company_is_rejected(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    company = await make_company(db_session)
    response = await client.post("/offers", json=offer_payload(company, company_id=999_999))
    assert response.status_code == 422


async def test_create_offer_validates_payload(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    company = await make_company(db_session)
    invalid_overrides: list[dict[str, Any]] = [
        {"salary_min": 30000, "salary_max": 10000},
        {"salary_min": -1},
        {"work_mode": "office"},
        {"salary_currency": "pln"},
        {"title": ""},
        {"source_url": "not-a-url"},
    ]
    for overrides in invalid_overrides:
        response = await client.post("/offers", json=offer_payload(company, **overrides))
        assert response.status_code == 422, overrides


async def test_create_offer_with_duplicate_source_url_conflicts(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    company = await make_company(db_session)
    await create(client, company)

    response = await client.post("/offers", json=offer_payload(company))

    assert response.status_code == 409


# --- read ---


async def test_get_offer(client: AsyncClient, db_session: AsyncSession) -> None:
    created = await create(client, await make_company(db_session))

    response = await client.get(f"/offers/{created['id']}")

    assert response.status_code == 200
    assert response.json() == created


async def test_get_missing_offer_returns_404(client: AsyncClient) -> None:
    response = await client.get("/offers/999999")
    assert response.status_code == 404


async def test_list_offers_paginates_newest_first(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    company = await make_company(db_session)
    for day in (1, 3, 2):
        await create(
            client,
            company,
            title=f"day {day}",
            source_url=f"https://jobs.example/{day}",
            published_at=f"2026-12-0{day}T00:00:00Z",
        )

    first = (await client.get("/offers", params={"limit": 2})).json()
    second = (await client.get("/offers", params={"limit": 2, "offset": 2})).json()

    assert first["total"] == 3
    assert [o["title"] for o in first["items"]] == ["day 3", "day 2"]
    assert [o["title"] for o in second["items"]] == ["day 1"]


async def test_list_offers_filters(client: AsyncClient, db_session: AsyncSession) -> None:
    acme = await make_company(db_session, "Acme")
    globex = await make_company(db_session, "Globex")
    await create(client, acme, source_url=None, work_mode="remote")
    await create(client, acme, source_url=None, work_mode="onsite")
    await create(client, globex, source_url=None, work_mode="remote")

    by_company = (await client.get("/offers", params={"company_id": acme.id})).json()
    by_mode = (await client.get("/offers", params={"work_mode": "remote"})).json()
    both = (
        await client.get("/offers", params={"company_id": acme.id, "work_mode": "remote"})
    ).json()

    assert by_company["total"] == 2
    assert by_mode["total"] == 2
    assert both["total"] == 1


async def test_list_offers_rejects_invalid_limit(client: AsyncClient) -> None:
    assert (await client.get("/offers", params={"limit": 0})).status_code == 422
    assert (await client.get("/offers", params={"limit": 101})).status_code == 422


# --- update ---


async def test_patch_offer_changes_only_sent_fields(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    created = await create(client, await make_company(db_session))

    response = await client.patch(
        f"/offers/{created['id']}", json={"title": "Lead Python Developer", "location": None}
    )

    assert response.status_code == 200
    body = response.json()
    assert body["title"] == "Lead Python Developer"
    assert body["location"] is None
    assert body["description"] == created["description"]
    assert body["salary_max"] == created["salary_max"]


async def test_patch_offer_checks_salary_against_stored_values(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    created = await create(client, await make_company(db_session))  # 20000-28000

    response = await client.patch(f"/offers/{created['id']}", json={"salary_min": 30000})

    assert response.status_code == 422


async def test_patch_offer_rejects_null_for_required_field(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    created = await create(client, await make_company(db_session))
    response = await client.patch(f"/offers/{created['id']}", json={"title": None})
    assert response.status_code == 422


async def test_patch_offer_source_url_conflict(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    company = await make_company(db_session)
    await create(client, company, source_url="https://jobs.example/a")
    other = await create(client, company, source_url="https://jobs.example/b")

    conflict = await client.patch(
        f"/offers/{other['id']}", json={"source_url": "https://jobs.example/a"}
    )
    same = await client.patch(
        f"/offers/{other['id']}", json={"source_url": "https://jobs.example/b"}
    )

    assert conflict.status_code == 409
    assert same.status_code == 200


async def test_patch_missing_offer_returns_404(client: AsyncClient) -> None:
    response = await client.patch("/offers/999999", json={"title": "x"})
    assert response.status_code == 404


# --- delete ---


async def test_delete_offer(client: AsyncClient, db_session: AsyncSession) -> None:
    created = await create(client, await make_company(db_session))

    response = await client.delete(f"/offers/{created['id']}")

    assert response.status_code == 204
    assert (await client.get(f"/offers/{created['id']}")).status_code == 404


async def test_delete_missing_offer_returns_404(client: AsyncClient) -> None:
    response = await client.delete("/offers/999999")
    assert response.status_code == 404


# --- background embedding jobs ---


async def test_create_offer_enqueues_embedding_job(
    client: AsyncClient, db_session: AsyncSession, job_queue: FakeJobQueue
) -> None:
    created = await create(client, await make_company(db_session))
    assert job_queue.jobs == [(EMBED_OFFERS, ([created["id"]],))]


async def test_patch_text_field_resets_embedding_and_enqueues(
    client: AsyncClient, db_session: AsyncSession, job_queue: FakeJobQueue
) -> None:
    created = await create(client, await make_company(db_session))
    offer = await db_session.get(JobOffer, created["id"])
    assert offer is not None
    offer.embedding = unit_vector(0)
    await db_session.flush()
    job_queue.jobs.clear()

    response = await client.patch(f"/offers/{created['id']}", json={"description": "New scope"})

    assert response.status_code == 200
    await db_session.refresh(offer)
    assert offer.embedding is None
    assert job_queue.jobs == [(EMBED_OFFERS, ([created["id"]],))]


@pytest.mark.parametrize(
    "changes",
    [
        {"salary_max": 29000},
        {"title": "Senior Python Developer"},  # same value as stored: nothing changes
    ],
)
async def test_patch_without_text_change_keeps_embedding(
    client: AsyncClient,
    db_session: AsyncSession,
    job_queue: FakeJobQueue,
    changes: dict[str, Any],
) -> None:
    created = await create(client, await make_company(db_session))
    offer = await db_session.get(JobOffer, created["id"])
    assert offer is not None
    offer.embedding = unit_vector(0)
    await db_session.flush()
    job_queue.jobs.clear()

    response = await client.patch(f"/offers/{created['id']}", json=changes)

    assert response.status_code == 200
    await db_session.refresh(offer)
    assert offer.embedding is not None
    assert job_queue.jobs == []


# --- authorization ---


async def test_offer_writes_require_admin_token(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    company = await make_company(db_session)
    created = await create(client, company)
    del client.headers["Authorization"]

    assert (await client.post("/offers", json=offer_payload(company))).status_code == 401
    assert (await client.patch(f"/offers/{created['id']}", json={"title": "x"})).status_code == 401
    assert (await client.delete(f"/offers/{created['id']}")).status_code == 401
    # Reads stay public.
    assert (await client.get(f"/offers/{created['id']}")).status_code == 200
    assert (await client.get("/offers")).status_code == 200


async def test_wrong_admin_token_is_forbidden(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    company = await make_company(db_session)
    client.headers["Authorization"] = "Bearer not-the-token"
    assert (await client.post("/offers", json=offer_payload(company))).status_code == 403


async def test_demo_session_is_read_only(client: AsyncClient, db_session: AsyncSession) -> None:
    company = await make_company(db_session)
    created = await create(client, company)
    cv = await make_user_with_cv(db_session)  # demo user
    del client.headers["Authorization"]
    login_as(client, cv.user_id)

    assert (await client.patch(f"/offers/{created['id']}", json={"title": "x"})).status_code == 401
    assert (await client.delete(f"/offers/{created['id']}")).status_code == 401
