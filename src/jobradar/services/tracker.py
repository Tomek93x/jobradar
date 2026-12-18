"""Application tracker: offers the user follows, their status, notes, history and reminders."""

from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload, selectinload

from jobradar.models import Application, ApplicationEvent, ApplicationStatus, JobOffer
from jobradar.visibility import is_visible

# No status change (and no follow-up) for this long -> remind to follow up.
FOLLOW_UP_AFTER = timedelta(days=7)
# Waiting for the employer; "saved" waits for the user, and offer/rejected are final.
FOLLOW_UP_STATUSES = frozenset({ApplicationStatus.APPLIED, ApplicationStatus.INTERVIEW})
MAX_NOTES_CHARS = 5000
ORDER = list(ApplicationStatus)

STATUS_LABELS = {
    ApplicationStatus.SAVED: "Zapisana",
    ApplicationStatus.APPLIED: "Wysłane CV",
    ApplicationStatus.INTERVIEW: "Rozmowa",
    ApplicationStatus.OFFER: "Oferta",
    ApplicationStatus.REJECTED: "Odmowa",
}


class TrackerError(ValueError):
    """Invalid input; the message is shown to the user (in Polish)."""


def neighbour(status: ApplicationStatus, step: int) -> ApplicationStatus | None:
    """The previous (-1) or next (+1) kanban column, if any."""
    index = ORDER.index(status) + step
    return ORDER[index] if 0 <= index < len(ORDER) else None


def follow_up_since(application: Application) -> datetime:
    """When the reminder clock started: the last status change or follow-up."""
    if application.followed_up_at and application.followed_up_at > application.status_changed_at:
        return application.followed_up_at
    return application.status_changed_at


def needs_follow_up(application: Application, now: datetime) -> bool:
    return (
        application.status in FOLLOW_UP_STATUSES
        and now - follow_up_since(application) >= FOLLOW_UP_AFTER
    )


async def track_offer(
    session: AsyncSession, user_id: int, offer_id: int, now: datetime, *, private: bool
) -> tuple[Application, bool]:
    """Save an offer to the tracker (idempotent); returns the entry and whether it is new."""
    offer = await session.get(JobOffer, offer_id)
    if offer is None or not is_visible(offer.source, private):
        raise TrackerError("Nie ma takiej oferty.")
    inserted = await session.scalar(
        insert(Application)
        .values(user_id=user_id, offer_id=offer_id, status=ApplicationStatus.SAVED,
                status_changed_at=now, notes="")
        .on_conflict_do_nothing(index_elements=["user_id", "offer_id"])
        .returning(Application.id)
    )  # fmt: skip
    if inserted is not None:
        session.add(
            ApplicationEvent(
                application_id=inserted,
                kind="created",
                to_status=ApplicationStatus.SAVED,
                created_at=now,
            )
        )
        await session.commit()
    application = await session.scalar(
        select(Application).where(Application.user_id == user_id, Application.offer_id == offer_id)
    )
    assert application is not None
    return application, inserted is not None


async def get_application(
    session: AsyncSession, user_id: int, application_id: int
) -> Application | None:
    """The user's own entry (with offer, company and history), or None."""
    return await session.scalar(
        select(Application)
        .where(Application.id == application_id, Application.user_id == user_id)
        .options(
            joinedload(Application.offer).joinedload(JobOffer.company),
            joinedload(Application.offer).selectinload(JobOffer.links),
            selectinload(Application.events),
        )
    )


async def change_status(
    session: AsyncSession, application: Application, status: ApplicationStatus, now: datetime
) -> None:
    if status == application.status:
        return
    session.add(
        ApplicationEvent(
            application_id=application.id,
            kind="status",
            from_status=application.status,
            to_status=status,
            created_at=now,
        )
    )
    application.status, application.status_changed_at = status, now
    await session.commit()


async def update_notes(
    session: AsyncSession, application: Application, notes: str, now: datetime
) -> None:
    notes = notes.replace("\r\n", "\n").strip()
    if len(notes) > MAX_NOTES_CHARS:
        raise TrackerError(f"Notatki są za długie (limit {MAX_NOTES_CHARS} znaków).")
    if notes == application.notes:
        return
    session.add(ApplicationEvent(application_id=application.id, kind="notes", created_at=now))
    application.notes = notes
    await session.commit()


async def mark_followed_up(session: AsyncSession, application: Application, now: datetime) -> None:
    session.add(ApplicationEvent(application_id=application.id, kind="follow_up", created_at=now))
    application.followed_up_at = now
    await session.commit()


async def delete_application(session: AsyncSession, application: Application) -> None:
    await session.delete(application)
    await session.commit()


@dataclass(frozen=True)
class Column:
    status: ApplicationStatus
    label: str
    items: list[Application]


async def board(session: AsyncSession, user_id: int) -> list[Column]:
    """All columns in order, each with its entries (latest change first); two queries."""
    rows = (
        await session.scalars(
            select(Application)
            .where(Application.user_id == user_id)
            .options(joinedload(Application.offer).joinedload(JobOffer.company))
            .order_by(Application.status_changed_at.desc(), Application.id.desc())
        )
    ).all()
    return [
        Column(status, STATUS_LABELS[status], [a for a in rows if a.status == status])
        for status in ORDER
    ]


async def tracked_statuses(
    session: AsyncSession, user_id: int, offer_ids: list[int]
) -> dict[int, ApplicationStatus]:
    """offer id -> tracker status, for "already saved" marks on offer lists."""
    if not offer_ids:
        return {}
    rows = await session.execute(
        select(Application.offer_id, Application.status).where(
            Application.user_id == user_id, Application.offer_id.in_(offer_ids)
        )
    )
    return {offer_id: status for offer_id, status in rows}


async def follow_ups_due(
    session: AsyncSession, now: datetime, user_id: int | None = None
) -> list[Application]:
    """Entries waiting for the employer with no change for FOLLOW_UP_AFTER (oldest first)."""
    since = func.greatest(Application.status_changed_at, Application.followed_up_at)
    query = (
        select(Application)
        .where(Application.status.in_(FOLLOW_UP_STATUSES), since <= now - FOLLOW_UP_AFTER)
        .options(joinedload(Application.offer).joinedload(JobOffer.company))
        .order_by(since, Application.id)
    )
    if user_id is not None:
        query = query.where(Application.user_id == user_id)
    return list((await session.scalars(query)).all())
