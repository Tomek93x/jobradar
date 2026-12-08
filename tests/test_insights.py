"""CV gap analysis ("Braki w CV") and market statistics ("Rynek")."""

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from jobradar.models import CV, EMBEDDING_DIM
from jobradar.repositories.insights import cv_gaps, skill_frequencies
from tests.conftest import QueryCounter, login_as
from tests.factories import make_company, make_offer, make_user_with_cv


def near(rank: int) -> list[float]:
    """Vectors ever further from the CV's axis as `rank` grows."""
    v = [0.0] * EMBEDDING_DIM
    v[0], v[1] = 1.0, rank / 10
    return v


async def gap_setup(session: AsyncSession) -> CV:
    cv = await make_user_with_cv(session)
    cv.content = "Python developer: FastAPI, PostgreSQL, Docker, k8s."
    cv.embedding = near(0)
    company = await make_company(session)
    catalogue = [
        ("nofluffjobs", ["Python", "Kubernetes", "Terraform", "AWS"]),
        ("nofluffjobs", ["Python", "Terraform", "AWS"]),
        ("arbeitnow", ["Python", "Terraform", "Kafka"]),
        ("remotive", ["Go", "AWS"]),
        ("manual", ["Rust", "Terraform"]),  # demo offer
    ]
    for rank, (source, skills) in enumerate(catalogue, start=1):
        offer = await make_offer(session, company, title=f"Offer {rank}", embedding=near(rank))
        offer.source, offer.skills = source, skills
    far = await make_offer(session, company, title="Far away", embedding=near(50))
    far.source, far.skills = "nofluffjobs", ["Cobol"]
    pending = await make_offer(session, company, title="Not extracted", embedding=near(1))
    pending.source = "nofluffjobs"  # skills NULL: not analysed yet
    await session.flush()
    return cv


async def test_skill_frequencies_over_the_best_matches(db_session: AsyncSession) -> None:
    cv = await gap_setup(db_session)

    analysed, counts = await skill_frequencies(db_session, cv.id, 4, real_only=True)

    assert analysed == 4  # the 4 nearest real offers with extracted skills
    assert counts == [("AWS", 3), ("Python", 3), ("Terraform", 3), ("Go", 1),
                      ("Kafka", 1), ("Kubernetes", 1)]  # fmt: skip


async def test_gaps_exclude_what_the_cv_already_has(db_session: AsyncSession) -> None:
    cv = await gap_setup(db_session)

    gaps = await cv_gaps(db_session, cv, top_n=5, real_only=False)

    assert gaps.analysed == 5
    assert [(s.name, s.percent) for s in gaps.missing] == [
        ("Terraform", 80), ("AWS", 60), ("Go", 20), ("Kafka", 20), ("Rust", 20),
    ]  # fmt: skip
    # "k8s" in the CV counts as Kubernetes
    assert [(s.name, s.percent) for s in gaps.present] == [("Python", 60), ("Kubernetes", 20)]


async def test_gaps_page(
    client: AsyncClient, db_session: AsyncSession, query_counter: QueryCounter
) -> None:
    cv = await gap_setup(db_session)
    login_as(client, cv.user_id)

    db_session.expunge_all()  # nothing cached in the identity map
    query_counter.reset()
    html = (await client.get(f"/app/cvs/{cv.id}/gaps?offers=real")).text

    # 5 real offers analysed (the page looks at the 50 nearest): Terraform in 3 of them
    assert "Czego brakuje" in html and "Terraform" in html and "--share: 60%" in html
    assert "Rust" not in html  # demo offer, "only real"
    assert "Python · 60%" in html and "Cobol" in html  # present ones with their share
    # user + CV + one aggregate query, whatever the number of offers and technologies
    queries = [q for q in query_counter.statements if q.lstrip()[:4].upper() in ("SELE", "WITH")]
    assert len(queries) == 3

    other = await make_user_with_cv(db_session, email="other@example.com")
    login_as(client, other.user_id)
    assert (await client.get(f"/app/cvs/{cv.id}/gaps")).status_code == 404


async def test_gaps_page_waits_for_the_cv_vector(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    cv = await make_user_with_cv(db_session)
    login_as(client, cv.user_id)
    html = (await client.get(f"/app/cvs/{cv.id}/gaps")).text
    assert "jeszcze liczony" in html
