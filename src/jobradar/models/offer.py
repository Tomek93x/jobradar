import enum
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    CheckConstraint,
    Computed,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column, relationship

from jobradar.db.base import Base, TimestampMixin
from jobradar.models.vector import embedding_column_type

if TYPE_CHECKING:
    from jobradar.models.company import Company
    from jobradar.models.match import MatchResult
    from jobradar.models.offer_link import OfferLink

# Offers entered by hand or loaded from the seed; everything else was fetched from a job
# source, and its full description must never be shown publicly (only used for embeddings).
PUBLIC_SOURCES = frozenset({"manual", "seed"})

# Full-text search configuration created by a migration: `simple` (no stemming, works for
# any language, including Polish, which stock Postgres has no dictionary for) behind
# `unaccent`, so "zrodlo" finds "źródło".
SIMPLE_TS_CONFIG = "jobradar_simple"

# Generated tsvector: the English config stems English words ("developers" -> "develop"),
# the simple one keeps every word as written. Title weighs most (A), then the technology
# tags (B), then the description (C).
SEARCH_VECTOR_SQL = (
    "setweight(to_tsvector('english'::regconfig, coalesce(title, '')), 'A') || "
    f"setweight(to_tsvector('{SIMPLE_TS_CONFIG}'::regconfig, coalesce(title, '')), 'A') || "
    f"setweight(jsonb_to_tsvector('{SIMPLE_TS_CONFIG}'::regconfig, technologies, "
    "'[\"string\"]'), 'B') || "
    "setweight(to_tsvector('english'::regconfig, coalesce(description, '')), 'C') || "
    f"setweight(to_tsvector('{SIMPLE_TS_CONFIG}'::regconfig, coalesce(description, '')), 'C')"
)


class WorkMode(enum.StrEnum):
    ONSITE = "onsite"
    HYBRID = "hybrid"
    REMOTE = "remote"


class JobOffer(TimestampMixin, Base):
    __tablename__ = "job_offers"
    __table_args__ = (
        CheckConstraint(
            "salary_min IS NULL OR salary_max IS NULL OR salary_min <= salary_max",
            name="salary_range",
        ),
        # No HNSW index on `embedding` on purpose: approximate search takes ~40 candidates
        # and only then applies WHERE (expired, demo vs real), so live offers went missing.
        # Exact k-NN over a few thousand offers takes milliseconds (docs: README, decisions).
        Index("ix_job_offers_search_vector", "search_vector", postgresql_using="gin"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    # RESTRICT: a company with offers cannot be deleted by accident.
    company_id: Mapped[int] = mapped_column(
        ForeignKey("companies.id", ondelete="RESTRICT"), index=True
    )
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text)
    location: Mapped[str | None] = mapped_column(String(200))
    # Stored as VARCHAR + CHECK (native_enum=False): adding a value needs no ALTER TYPE.
    work_mode: Mapped[WorkMode] = mapped_column(
        Enum(
            WorkMode,
            native_enum=False,
            length=20,
            values_callable=lambda e: [m.value for m in e],
            validate_strings=True,
            create_constraint=True,
            name="work_mode",
        )
    )
    seniority: Mapped[str | None] = mapped_column(String(50))
    salary_min: Mapped[int | None] = mapped_column(Integer)
    salary_max: Mapped[int | None] = mapped_column(Integer)
    salary_currency: Mapped[str | None] = mapped_column(String(3))
    source_url: Mapped[str | None] = mapped_column(String(1000), unique=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    embedding: Mapped[list[float] | None] = mapped_column(embedding_column_type(), nullable=True)

    # --- fetched offers (job sources) ---
    # "manual"/"seed", or the name of the job source that first reported the offer.
    source: Mapped[str] = mapped_column(String(40), default="manual", server_default="manual")
    technologies: Mapped[list[str]] = mapped_column(JSONB, default=list, server_default="[]")
    # Canonical technologies (dictionary + LLM fallback) from the tags, title and description;
    # NULL = not extracted yet (new or changed offer). Used by "Braki w CV" and "Rynek".
    # none_as_null: Python None must be SQL NULL (not JSON null), or `IS NULL` misses it.
    skills: Mapped[list[str] | None] = mapped_column(JSONB(none_as_null=True))
    # Normalised company + title + city: the same offer on several portals is one record.
    fingerprint: Mapped[str | None] = mapped_column(String(64), index=True)
    # Hash of the fetched fields: an update is written (and re-embedded) only on change.
    content_hash: Mapped[str | None] = mapped_column(String(64))
    valid_through: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Full-text search (hybrid search with the embeddings); computed by Postgres. Deferred:
    # never loaded with the offer, only used in WHERE / ORDER BY.
    search_vector: Mapped[str] = mapped_column(
        TSVECTOR, Computed(SEARCH_VECTOR_SQL, persisted=True), deferred=True
    )
    # Set when the offer disappeared from its sources; expired offers are not matched.
    expired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)

    company: Mapped["Company"] = relationship(back_populates="offers")
    matches: Mapped[list["MatchResult"]] = relationship(
        back_populates="offer", cascade="all, delete-orphan", passive_deletes=True
    )
    links: Mapped[list["OfferLink"]] = relationship(
        back_populates="offer",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="OfferLink.id",
    )

    @property
    def description_is_public(self) -> bool:
        return self.source in PUBLIC_SOURCES
