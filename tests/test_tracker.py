"""Application tracker: statuses, history, notes, follow-up reminders and the kanban pages."""

from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from jobradar.models import Application, ApplicationEvent, ApplicationStatus, JobOffer, User
from jobradar.services.tracker import (
    MAX_NOTES_CHARS,
    TrackerError,
    board,
    change_status,
    follow_ups_due,
    mark_followed_up,
    needs_follow_up,
    neighbour,
    track_offer,
    update_notes,
)
from tests.conftest import login_as
from tests.factories import make_company, make_offer, make_user_with_cv

NOW = datetime(2026, 12, 8, 12, 0, tzinfo=UTC)
S = ApplicationStatus


async def setup(session: AsyncSession, offers: int = 2) -> tuple[int, list[JobOffer]]:
    cv = await make_user_with_cv(session)
    company = await make_company(session, name="Acme")
    made = [await make_offer(session, company, title=f"Backend {i}") for i in range(offers)]
    return cv.user_id, made


async def events(session: AsyncSession, application: Application) -> list[tuple[str, str | None]]:
    rows = await session.scalars(
        select(ApplicationEvent)
        .where(ApplicationEvent.application_id == application.id)
        .order_by(ApplicationEvent.id)
    )
    return [(e.kind, e.to_status.value if e.to_status else None) for e in rows]


def test_neighbour_columns() -> None:
    assert neighbour(S.SAVED, -1) is None and neighbour(S.SAVED, 1) is S.APPLIED
    assert neighbour(S.REJECTED, 1) is None and neighbour(S.REJECTED, -1) is S.OFFER


async def test_track_offer_is_idempotent_and_starts_the_history(db_session: AsyncSession) -> None:
    user_id, (offer, _) = await setup(db_session)

    first, created = await track_offer(db_session, user_id, offer.id, NOW, private=True)
    again, created_again = await track_offer(db_session, user_id, offer.id, NOW, private=True)

    assert created and not created_again and first.id == again.id
    assert first.status is S.SAVED and first.status_changed_at == NOW
    assert await events(db_session, first) == [("created", "saved")]
    with pytest.raises(TrackerError):
        await track_offer(db_session, user_id, 999_999, NOW, private=True)


async def test_status_changes_are_recorded(db_session: AsyncSession) -> None:
    user_id, (offer, _) = await setup(db_session)
    application, _ = await track_offer(db_session, user_id, offer.id, NOW, private=True)

    later = NOW + timedelta(days=2)
    await change_status(db_session, application, S.APPLIED, later)
    await change_status(db_session, application, S.APPLIED, later + timedelta(days=1))  # no-op

    assert application.status is S.APPLIED and application.status_changed_at == later
    assert await events(db_session, application) == [("created", "saved"), ("status", "applied")]


async def test_notes_are_saved_with_a_history_entry_and_a_limit(db_session: AsyncSession) -> None:
    user_id, (offer, _) = await setup(db_session)
    application, _ = await track_offer(db_session, user_id, offer.id, NOW, private=True)

    await update_notes(db_session, application, "  Rozmowa z Anią\r\nw piątek  ", NOW)
    await update_notes(db_session, application, "Rozmowa z Anią\nw piątek", NOW)  # unchanged

    assert application.notes == "Rozmowa z Anią\nw piątek"
    assert [kind for kind, _ in await events(db_session, application)] == ["created", "notes"]
    with pytest.raises(TrackerError, match="za długie"):
        await update_notes(db_session, application, "x" * (MAX_NOTES_CHARS + 1), NOW)


async def test_follow_up_after_seven_days_waiting_for_the_employer(
    db_session: AsyncSession,
) -> None:
    user_id, offers = await setup(db_session, offers=4)
    entries = [(await track_offer(db_session, user_id, o.id, NOW, private=True))[0] for o in offers]
    applied, interview, saved, rejected = entries
    for entry, status in zip(entries, (S.APPLIED, S.INTERVIEW, S.SAVED, S.REJECTED), strict=True):
        await change_status(db_session, entry, status, NOW)

    six_days, week = NOW + timedelta(days=6, hours=23), NOW + timedelta(days=7)
    assert not needs_follow_up(applied, six_days)
    assert needs_follow_up(applied, week) and needs_follow_up(interview, week)
    # "saved" waits for the user and rejected/offer are final: no reminders
    assert not needs_follow_up(saved, week + timedelta(days=30))
    assert not needs_follow_up(rejected, week + timedelta(days=30))
    assert [a.id for a in await follow_ups_due(db_session, week)] == [applied.id, interview.id]

    await mark_followed_up(db_session, applied, week)  # restarts the clock

    assert not needs_follow_up(applied, week + timedelta(days=6))
    assert needs_follow_up(applied, week + timedelta(days=7))
    assert [a.id for a in await follow_ups_due(db_session, week + timedelta(days=1))] == [
        interview.id
    ]
    other = await make_user_with_cv(db_session, email="other@example.com")
    assert await follow_ups_due(db_session, week, user_id=other.user_id) == []


async def test_board_groups_entries_by_column(db_session: AsyncSession) -> None:
    user_id, (first, second) = await setup(db_session)
    a, _ = await track_offer(db_session, user_id, first.id, NOW, private=True)
    await track_offer(db_session, user_id, second.id, NOW, private=True)
    await change_status(db_session, a, S.INTERVIEW, NOW)

    columns = await board(db_session, user_id)

    assert [c.status for c in columns] == list(S)
    assert {c.status: [x.offer.title for x in c.items] for c in columns if c.items} == {
        S.SAVED: ["Backend 1"],
        S.INTERVIEW: ["Backend 0"],
    }


async def test_deleting_a_user_deletes_the_tracker(db_session: AsyncSession) -> None:
    user_id, (offer, _) = await setup(db_session)
    await track_offer(db_session, user_id, offer.id, NOW, private=True)
    await db_session.execute(delete(User).where(User.id == user_id))
    assert (await db_session.scalars(select(Application))).all() == []
    assert (await db_session.scalars(select(ApplicationEvent))).all() == []


# --- pages ---


async def test_tracker_requires_login(client: AsyncClient) -> None:
    assert (await client.get("/app/tracker")).status_code == 303


async def test_save_from_offers_page_then_move_on_the_board(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    user_id, (offer, _) = await setup(db_session)
    login_as(client, user_id)
    htmx = {"HX-Request": "true"}

    saved = await client.post(f"/app/tracker/offers/{offer.id}", headers=htmx)
    assert saved.status_code == 200 and "w trackerze: Zapisana" in saved.text
    assert "w trackerze: Zapisana" in (await client.get("/app/offers?source=")).text

    application = await db_session.scalar(select(Application))
    assert application is not None
    moved = await client.post(
        f"/app/tracker/{application.id}/status", data={"status": "interview"}, headers=htmx
    )
    assert moved.status_code == 200 and moved.text.lstrip().startswith('<div id="board"')
    interview_column = moved.text.split('data-status="interview"')[1].split("</section>")[0]
    assert "Backend 0" in interview_column

    page = (await client.get("/app/tracker")).text
    assert "Tracker aplikacji" in page and "tracker.js" in page


async def test_plain_forms_work_without_javascript(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    user_id, (offer, _) = await setup(db_session)
    login_as(client, user_id)

    saved = await client.post(f"/app/tracker/offers/{offer.id}")
    assert saved.status_code == 303
    entry_url = saved.headers["location"]
    entry_id = int(entry_url.rstrip("/").split("/")[-1])

    moved = await client.post(
        f"/app/tracker/{entry_id}/status", data={"status": "applied", "back": "entry"}
    )
    assert moved.status_code == 303 and moved.headers["location"] == entry_url
    notes = await client.post(f"/app/tracker/{entry_id}/notes", data={"notes": "HR: Ania"})
    assert notes.status_code == 303

    page = (await client.get(entry_url)).text
    assert "HR: Ania" in page and "Zapisana → Wysłane CV" in page

    too_long = await client.post(
        f"/app/tracker/{entry_id}/notes", data={"notes": "x" * (MAX_NOTES_CHARS + 1)}
    )
    assert too_long.status_code == 422 and "za długie" in too_long.text

    gone = await client.post(f"/app/tracker/{entry_id}/delete")
    assert gone.status_code == 303 and (await client.get(entry_url)).status_code == 404


async def test_follow_up_reminder_on_the_board(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    user_id, (offer, _) = await setup(db_session)
    application, _ = await track_offer(db_session, user_id, offer.id, NOW, private=True)
    await change_status(db_session, application, S.APPLIED, datetime.now(UTC) - timedelta(days=8))
    login_as(client, user_id)

    page = (await client.get("/app/tracker")).text
    assert "Czas na follow-up (1)" in page and "8 dni bez odzewu" in page

    done = await client.post(
        f"/app/tracker/{application.id}/follow-up", headers={"HX-Request": "true"}
    )
    assert done.status_code == 200 and "bez odzewu" not in done.text


async def test_other_users_entries_are_not_found(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    user_id, (offer, _) = await setup(db_session)
    application, _ = await track_offer(db_session, user_id, offer.id, NOW, private=True)
    intruder = await make_user_with_cv(db_session, email="intruder@example.com")
    login_as(client, intruder.user_id)

    assert (await client.get(f"/app/tracker/{application.id}")).status_code == 404
    status_change = await client.post(
        f"/app/tracker/{application.id}/status", data={"status": "offer"}
    )
    assert status_change.status_code == 404
    assert (await client.post(f"/app/tracker/{application.id}/delete")).status_code == 404
    assert (await client.post("/app/tracker/offers/999999")).status_code == 404
