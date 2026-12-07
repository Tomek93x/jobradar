from collections import Counter

import pytest
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from jobradar import cli
from jobradar.models import CV, Company, JobOffer, User
from jobradar.seed import SeedData, load_seed_data, seed_database
from tests.factories import unit_vector


def test_seed_data_is_valid_and_varied() -> None:
    data = load_seed_data()

    assert len(data.offers) == 50
    assert len(data.companies) >= 5
    seniorities = Counter(o.seniority for o in data.offers)
    assert {"junior", "mid", "senior", "lead"} <= set(seniorities)
    assert {o.work_mode for o in data.offers} == {"onsite", "hybrid", "remote"}
    assert {"PLN", "EUR"} <= {o.salary_currency for o in data.offers}
    # Mix of Polish and English descriptions.
    polish = [o for o in data.offers if "Wymagania" in o.description]
    english = [o for o in data.offers if "Requirements" in o.description]
    assert len(polish) >= 20
    assert len(english) >= 10


def test_seed_data_rejects_unknown_company() -> None:
    raw = load_seed_data().model_dump()
    raw["offers"][0]["company"] = "Does Not Exist"
    with pytest.raises(ValidationError, match="unknown companies"):
        SeedData.model_validate(raw)


async def _count(session: AsyncSession, model: type) -> int:
    return (await session.execute(select(func.count()).select_from(model))).scalar_one()


async def test_seed_creates_everything(db_session: AsyncSession) -> None:
    data = load_seed_data()

    stats = await seed_database(db_session, data)

    assert stats.offers_created == 50
    assert stats.companies_created == len(data.companies)
    assert (stats.users_created, stats.cvs_created) == (1, 1)
    assert await _count(db_session, JobOffer) == 50
    demo = (await db_session.execute(select(User))).scalar_one()
    assert demo.is_demo is True
    assert await _count(db_session, CV) == 1


async def test_seed_is_idempotent(db_session: AsyncSession) -> None:
    data = load_seed_data()
    await seed_database(db_session, data)

    stats = await seed_database(db_session, data)

    assert stats.offers_created == stats.offers_updated == stats.companies_created == 0
    assert stats.users_created == stats.cvs_created == stats.cvs_updated == 0
    assert await _count(db_session, JobOffer) == 50
    assert await _count(db_session, Company) == len(data.companies)


async def test_reseed_with_changed_offer_resets_its_embedding(db_session: AsyncSession) -> None:
    data = load_seed_data()
    await seed_database(db_session, data)
    offer = (
        await db_session.execute(
            select(JobOffer).where(JobOffer.source_url == data.offers[0].source_url)
        )
    ).scalar_one()
    offer.embedding = unit_vector(0)
    await db_session.flush()

    data.offers[0].description += " Nowy benefit: karta sportowa."
    stats = await seed_database(db_session, data)

    assert stats.offers_updated == 1
    await db_session.refresh(offer)
    assert offer.embedding is None
    assert offer.description.endswith("karta sportowa.")


def test_cli_seed_command_runs_seed(monkeypatch: pytest.MonkeyPatch) -> None:
    called: list[str] = []

    async def fake_seed() -> None:
        called.append("seed")

    monkeypatch.setattr(cli, "_seed", fake_seed)
    cli.main(["seed"])

    assert called == ["seed"]


def test_cli_requires_a_command() -> None:
    with pytest.raises(SystemExit):
        cli.main([])
