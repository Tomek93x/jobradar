"""GDPR for guest CVs: automatic deletion after 24 h, 'Usuń moje CV teraz', logout."""

from datetime import UTC, datetime, timedelta
from typing import Any

from httpx import AsyncClient
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from jobradar import worker
from jobradar.models import CV, LlmUsage, MatchResult, User
from jobradar.services.guests import purge_expired_guest_data
from jobradar.web.templating import time_left
from tests.conftest import login_as
from tests.factories import make_company, make_offer, make_user_with_cv
from tests.test_guest_cv import cv_id_from, upload
from tests.test_web_assessment import worker_ctx


async def guest_with_match(client: AsyncClient, session: AsyncSession) -> tuple[int, int]:
    """Upload a CV as a guest and give it a stored assessment; returns (user id, CV id)."""
    cv_id = cv_id_from(await upload(client))
    company = await make_company(session, name=f"Company of CV {cv_id}")
    offer = await make_offer(session, company, title="Offer", description=f"CV {cv_id}")
    session.add(MatchResult(cv_id=cv_id, offer_id=offer.id, similarity=0.8, llm_score=70))
    await session.flush()
    user_id = (await session.execute(select(CV.user_id).where(CV.id == cv_id))).scalar_one()
    return user_id, cv_id


async def exists(session: AsyncSession, model: Any, row_id: int) -> bool:
    query = select(func.count()).select_from(model).where(model.id == row_id)
    return bool((await session.execute(query)).scalar_one())


async def match_rows(session: AsyncSession) -> int:
    return (await session.execute(select(func.count(MatchResult.id)))).scalar_one()


# --- the page ---


async def test_guest_page_shows_expiry_gemini_notice_and_delete_button(
    client: AsyncClient,
) -> None:
    cv_id = cv_id_from(await upload(client))

    html = (await client.get(f"/app/cvs/{cv_id}")).text

    assert "usuniemy je razem z ocenami za 24 h." in html  # rounded up to whole minutes
    assert "Google Gemini" in html
    assert "Usuń moje CV teraz" in html and 'action="http://test/app/cv/delete"' in html


async def test_demo_page_has_no_delete_button(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    cv = await make_user_with_cv(db_session)
    login_as(client, cv.user_id)
    html = (await client.get(f"/app/cvs/{cv.id}")).text
    assert "Usuń moje CV teraz" not in html
    assert "Sprawdź własne CV zamiast CV demo" in html


def test_time_left_formatting() -> None:
    now = datetime(2026, 12, 8, 12, 0, tzinfo=UTC)
    assert time_left(now + timedelta(hours=24), now) == "24 h"
    assert time_left(now + timedelta(hours=3, minutes=20), now) == "3 h 20 min"
    assert time_left(now + timedelta(seconds=30), now) == "1 min"
    assert time_left(now - timedelta(minutes=5), now) == "0 min"


# --- deleting now ---


async def test_delete_now_removes_cv_assessments_and_session(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    user_id, cv_id = await guest_with_match(client, db_session)

    response = await client.post("/app/cv/delete")

    assert response.status_code == 303
    assert response.headers["location"].endswith("/?deleted=true")
    assert not await exists(db_session, User, user_id)
    assert not await exists(db_session, CV, cv_id)
    assert await match_rows(db_session) == 0
    landing = await client.get("/?deleted=true")
    assert "zostały usunięte" in landing.text
    assert "Wyloguj" not in landing.text  # logged out
    assert (await client.get(f"/app/cvs/{cv_id}")).status_code == 303


async def test_deleting_does_not_reset_the_ip_limits(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await guest_with_match(client, db_session)
    await client.post("/app/cv/delete")

    rows = (await db_session.execute(select(LlmUsage.quota_key, LlmUsage.user_id))).all()

    assert [(key, uid) for key, uid in rows] == [("cv-upload:ip:127.0.0.1", None)]


async def test_demo_account_cannot_be_deleted(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    cv = await make_user_with_cv(db_session)
    user_id = cv.user_id
    login_as(client, user_id)

    assert (await client.post("/app/cv/delete")).status_code == 403
    assert await exists(db_session, User, user_id)


async def test_logout_of_a_guest_deletes_their_data(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    user_id, cv_id = await guest_with_match(client, db_session)

    response = await client.post("/logout")

    assert response.headers["location"].endswith("/?deleted=true")
    assert not await exists(db_session, CV, cv_id)
    assert not await exists(db_session, User, user_id)


async def test_logout_of_demo_keeps_data(client: AsyncClient, db_session: AsyncSession) -> None:
    cv = await make_user_with_cv(db_session)
    cv_id = cv.id
    login_as(client, cv.user_id)

    response = await client.post("/logout")

    assert not response.headers["location"].endswith("deleted=true")
    assert await exists(db_session, CV, cv_id)


# --- automatic deletion ---


async def test_purge_deletes_only_expired_guests(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    expired_user, expired_cv = await guest_with_match(client, db_session)
    await db_session.execute(
        update(User)
        .where(User.id == expired_user)
        .values(expires_at=datetime.now(UTC) - timedelta(minutes=1))
    )
    client.cookies.clear()
    active_user, active_cv = await guest_with_match(client, db_session)
    demo = await make_user_with_cv(db_session)
    demo_cv = demo.id

    stats = await purge_expired_guest_data(db_session)

    assert stats.guests == 1
    assert not await exists(db_session, User, expired_user)
    assert not await exists(db_session, CV, expired_cv)
    assert await exists(db_session, CV, active_cv) and await exists(db_session, User, active_user)
    assert await exists(db_session, CV, demo_cv)
    assert await match_rows(db_session) == 1  # only the active guest's assessment is left


async def test_purge_forgets_ip_addresses_after_the_quota_window(
    db_session: AsyncSession,
) -> None:
    cv = await make_user_with_cv(db_session)
    old = datetime.now(UTC) - timedelta(hours=25)
    recent = datetime.now(UTC) - timedelta(hours=1)
    db_session.add_all(
        [
            LlmUsage(user_id=None, quota_key="ip:203.0.113.1", model="m", created_at=old),
            LlmUsage(user_id=None, quota_key="cv-upload:ip:203.0.113.1", model="m", created_at=old),
            LlmUsage(user_id=None, quota_key="ip:203.0.113.2", model="m", created_at=recent),
            LlmUsage(user_id=cv.user_id, quota_key=f"user:{cv.user_id}", model="m", created_at=old),
        ]
    )
    await db_session.flush()

    stats = await purge_expired_guest_data(db_session)

    keys = sorted((await db_session.execute(select(LlmUsage.quota_key))).scalars())
    assert stats.usage_rows == 2
    assert keys == ["ip:203.0.113.2", f"user:{cv.user_id}"]  # per-user usage is kept


async def test_worker_runs_the_purge_every_15_minutes(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    job = next(j for j in worker.WorkerSettings.cron_jobs if j.name == "cron:purge_guests")
    assert job.name == "cron:purge_guests"
    assert job.minute == {0, 15, 30, 45} and job.run_at_startup and job.unique

    user_id, _ = await guest_with_match(client, db_session)
    await db_session.execute(
        update(User)
        .where(User.id == user_id)
        .values(expires_at=datetime.now(UTC) - timedelta(minutes=1))
    )
    assert await worker.purge_guests(worker_ctx(db_session, None)) == 1
    assert not await exists(db_session, User, user_id)
