import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from jobradar.models import CV, Company, JobOffer, MatchResult, User
from tests.factories import make_company, make_offer, make_user_with_cv, unit_vector


async def test_user_defaults_and_timestamps(db_session: AsyncSession) -> None:
    user = User(email="a@example.com", full_name="A")
    db_session.add(user)
    await db_session.flush()
    await db_session.refresh(user)

    assert user.is_demo is False
    assert user.created_at is not None
    assert user.updated_at is not None


async def test_user_email_is_unique(db_session: AsyncSession) -> None:
    db_session.add_all(
        [User(email="x@example.com", full_name="X"), User(email="x@example.com", full_name="Y")]
    )
    with pytest.raises(IntegrityError):
        await db_session.flush()


async def test_match_result_links_cv_and_offer(db_session: AsyncSession) -> None:
    cv = await make_user_with_cv(db_session)
    offer = await make_offer(db_session, await make_company(db_session))
    db_session.add(MatchResult(cv=cv, offer=offer, similarity=0.87, llm_score=80))
    await db_session.flush()

    match = (await db_session.execute(select(MatchResult))).scalar_one()
    assert (match.cv_id, match.offer_id) == (cv.id, offer.id)


async def test_match_result_is_unique_per_cv_and_offer(db_session: AsyncSession) -> None:
    cv = await make_user_with_cv(db_session)
    offer = await make_offer(db_session, await make_company(db_session))
    db_session.add_all(
        [
            MatchResult(cv=cv, offer=offer, similarity=0.5),
            MatchResult(cv=cv, offer=offer, similarity=0.6),
        ]
    )
    with pytest.raises(IntegrityError):
        await db_session.flush()


async def test_llm_score_must_be_between_0_and_100(db_session: AsyncSession) -> None:
    cv = await make_user_with_cv(db_session)
    offer = await make_offer(db_session, await make_company(db_session))
    db_session.add(MatchResult(cv=cv, offer=offer, similarity=0.5, llm_score=101))
    with pytest.raises(IntegrityError):
        await db_session.flush()


async def test_offer_salary_range_is_validated(db_session: AsyncSession) -> None:
    offer = await make_offer(db_session, await make_company(db_session))
    offer.salary_min, offer.salary_max = 20_000, 10_000
    with pytest.raises(IntegrityError):
        await db_session.flush()


async def test_deleting_user_cascades_to_cvs_and_matches(db_session: AsyncSession) -> None:
    cv = await make_user_with_cv(db_session)
    offer = await make_offer(db_session, await make_company(db_session))
    db_session.add(MatchResult(cv=cv, offer=offer, similarity=0.5))
    await db_session.flush()

    await db_session.delete(cv.user)
    await db_session.flush()

    assert await db_session.scalar(select(func.count()).select_from(CV)) == 0
    assert await db_session.scalar(select(func.count()).select_from(MatchResult)) == 0
    assert await db_session.scalar(select(func.count()).select_from(JobOffer)) == 1


async def test_company_with_offers_cannot_be_deleted(db_session: AsyncSession) -> None:
    company = await make_company(db_session)
    await make_offer(db_session, company)

    # Core DELETE, so the database FK (ON DELETE RESTRICT) is tested, not ORM behaviour.
    with pytest.raises(IntegrityError):
        await db_session.execute(delete(Company).where(Company.id == company.id))


async def test_offers_can_be_ranked_by_cosine_distance(db_session: AsyncSession) -> None:
    company = await make_company(db_session)
    await make_offer(db_session, company, title="far", embedding=unit_vector(1))
    await make_offer(db_session, company, title="near", embedding=unit_vector(0))

    query = select(JobOffer.title).order_by(JobOffer.embedding.cosine_distance(unit_vector(0)))
    titles = (await db_session.execute(query)).scalars().all()
    assert titles == ["near", "far"]
