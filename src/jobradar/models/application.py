import enum
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, Enum, ForeignKey, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from jobradar.db.base import Base, TimestampMixin

if TYPE_CHECKING:
    from jobradar.models.offer import JobOffer


class ApplicationStatus(enum.StrEnum):
    """Kanban columns, in this order."""

    SAVED = "saved"
    APPLIED = "applied"
    INTERVIEW = "interview"
    OFFER = "offer"
    REJECTED = "rejected"


def _status_enum(name: str) -> Enum:
    return Enum(
        ApplicationStatus,
        native_enum=False,
        length=20,
        values_callable=lambda e: [m.value for m in e],
        validate_strings=True,
        create_constraint=True,
        name=name,
    )


class Application(TimestampMixin, Base):
    """One offer the user tracks: where the application stands, notes, history."""

    __tablename__ = "applications"
    __table_args__ = (UniqueConstraint("user_id", "offer_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    # CASCADE: deleting a guest (GDPR) or an offer removes its tracker entries.
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    offer_id: Mapped[int] = mapped_column(
        ForeignKey("job_offers.id", ondelete="CASCADE"), index=True
    )
    status: Mapped[ApplicationStatus] = mapped_column(
        _status_enum("application_status"), default=ApplicationStatus.SAVED
    )
    notes: Mapped[str] = mapped_column(Text, default="", server_default="")
    status_changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    # "I followed up": restarts the 7-day reminder clock without changing the status.
    followed_up_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    offer: Mapped["JobOffer"] = relationship()
    events: Mapped[list["ApplicationEvent"]] = relationship(
        back_populates="application",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="ApplicationEvent.id.desc()",
    )


class ApplicationEvent(Base):
    """History of an application: status changes, note edits, follow-ups."""

    __tablename__ = "application_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    application_id: Mapped[int] = mapped_column(
        ForeignKey("applications.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column(String(20))  # created | status | notes | follow_up
    from_status: Mapped[ApplicationStatus | None] = mapped_column(
        _status_enum("application_event_from_status")
    )
    to_status: Mapped[ApplicationStatus | None] = mapped_column(
        _status_enum("application_event_to_status")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    application: Mapped[Application] = relationship(back_populates="events")
