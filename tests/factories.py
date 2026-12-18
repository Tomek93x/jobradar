"""Small helpers for creating test data directly through the ORM."""

from sqlalchemy.ext.asyncio import AsyncSession

from jobradar.models import CV, EMBEDDING_DIM, Company, JobOffer, User, WorkMode


def unit_vector(index: int) -> list[float]:
    """One-hot vector: handy for predictable cosine similarities."""
    vec = [0.0] * EMBEDDING_DIM
    vec[index] = 1.0
    return vec


async def make_company(session: AsyncSession, name: str = "Acme") -> Company:
    company = Company(name=name, website="https://acme.example")
    session.add(company)
    await session.flush()
    return company


async def make_offer(
    session: AsyncSession,
    company: Company,
    title: str = "Python Developer",
    embedding: list[float] | None = None,
    description: str = "Build async APIs with FastAPI.",
) -> JobOffer:
    offer = JobOffer(
        company=company,
        title=title,
        description=description,
        work_mode=WorkMode.REMOTE,
        embedding=embedding,
    )
    session.add(offer)
    await session.flush()
    return offer


async def make_user_with_cv(
    session: AsyncSession, email: str = "demo@example.com", *, owner: bool = False
) -> CV:
    """A demo user with a CV, or with `owner` the project owner (sees portal offers)."""
    user = User(email=email, full_name="Demo User", is_demo=not owner, is_owner=owner)
    cv = CV(user=user, title="Backend CV", content="Python, FastAPI, PostgreSQL")
    session.add(cv)
    await session.flush()
    return cv
