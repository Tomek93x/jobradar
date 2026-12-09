"""Idempotent seeding: running it again updates rows in place instead of duplicating them."""

from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from jobradar.models import CV, Company, JobOffer, RelevanceLabel, User
from jobradar.seed.loader import SOURCE_URL_PREFIX, SeedData


@dataclass
class SeedStats:
    companies_created: int = 0
    offers_created: int = 0
    offers_updated: int = 0
    users_created: int = 0
    cvs_created: int = 0
    cvs_updated: int = 0
    labels_created: int = 0


def _apply(obj: Any, fields: dict[str, Any]) -> bool:
    """Set fields on an ORM object; return True if anything changed."""
    changed = False
    for key, value in fields.items():
        if getattr(obj, key) != value:
            setattr(obj, key, value)
            changed = True
    return changed


async def seed_database(session: AsyncSession, data: SeedData) -> SeedStats:
    stats = SeedStats()

    existing_companies = {
        c.name: c for c in (await session.execute(select(Company))).scalars().all()
    }
    for seed_company in data.companies:
        company = existing_companies.get(seed_company.name)
        if company is None:
            company = Company(name=seed_company.name)
            session.add(company)
            existing_companies[company.name] = company
            stats.companies_created += 1
        company.website = seed_company.website
    await session.flush()

    source_urls = [o.source_url for o in data.offers]
    existing_offers = {
        o.source_url: o
        for o in (
            await session.execute(select(JobOffer).where(JobOffer.source_url.in_(source_urls)))
        ).scalars()
    }
    for seed_offer in data.offers:
        fields = seed_offer.offer_fields()
        fields["company_id"] = existing_companies[seed_offer.company].id
        offer = existing_offers.get(seed_offer.source_url)
        if offer is None:
            session.add(JobOffer(**fields))
            stats.offers_created += 1
        elif _apply(offer, fields):
            offer.embedding = None  # content changed: the old vector is stale
            stats.offers_updated += 1

    seed_user = data.demo_user
    user = (
        await session.execute(select(User).where(User.email == seed_user.email))
    ).scalar_one_or_none()
    if user is None:
        user = User(email=seed_user.email, full_name=seed_user.full_name, is_demo=True)
        session.add(user)
        await session.flush()
        stats.users_created += 1
    else:
        _apply(user, {"full_name": seed_user.full_name, "is_demo": True})

    cv = (
        await session.execute(
            select(CV).where(CV.user_id == user.id, CV.title == seed_user.cv.title)
        )
    ).scalar_one_or_none()
    if cv is None:
        cv = CV(user_id=user.id, title=seed_user.cv.title, content=seed_user.cv.content)
        session.add(cv)
        stats.cvs_created += 1
    elif _apply(cv, {"content": seed_user.cv.content}):
        cv.embedding = None
        stats.cvs_updated += 1

    await session.flush()
    stats.labels_created = await _seed_labels(session, data, cv.id)
    await session.commit()
    return stats


async def _seed_labels(session: AsyncSession, data: SeedData, cv_id: int) -> int:
    """Insert the demo CV's evaluation labels; labels changed in the app are kept."""
    if not data.eval_labels.labels:
        return 0
    urls = {SOURCE_URL_PREFIX + slug: label for slug, label in data.eval_labels.labels.items()}
    offers = await session.execute(
        select(JobOffer.id, JobOffer.source_url).where(JobOffer.source_url.in_(urls))
    )
    rows = [{"cv_id": cv_id, "offer_id": oid, "label": urls[url or ""]} for oid, url in offers]
    result = await session.execute(
        insert(RelevanceLabel)
        .values(rows)
        .on_conflict_do_nothing(index_elements=["cv_id", "offer_id"])
        .returning(RelevanceLabel.id)
    )
    return len(result.all())
