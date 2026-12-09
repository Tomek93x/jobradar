"""Loads and validates the seed JSON files shipped inside the package."""

import json
from datetime import UTC, date, datetime, time
from importlib import resources
from typing import Annotated, Any

from pydantic import BaseModel, Field, model_validator

from jobradar.models import WorkMode
from jobradar.schemas.offer import check_salary_range

SOURCE_URL_PREFIX = "https://jobs.jobradar.example/offers/"


class SeedCompany(BaseModel):
    name: str
    website: str | None = None


class SeedOffer(BaseModel):
    slug: Annotated[str, Field(pattern=r"^[a-z0-9-]+$")]
    company: str
    title: str
    description: str
    location: str | None
    work_mode: WorkMode
    seniority: str | None
    salary_min: int | None
    salary_max: int | None
    salary_currency: str | None
    published_at: date

    @model_validator(mode="after")
    def _salary_range(self) -> "SeedOffer":
        check_salary_range(self.salary_min, self.salary_max)
        return self

    @property
    def source_url(self) -> str:
        return SOURCE_URL_PREFIX + self.slug

    def offer_fields(self) -> dict[str, Any]:
        """Column values for JobOffer (without company_id)."""
        return {
            "title": self.title,
            "description": self.description,
            "location": self.location,
            "work_mode": self.work_mode,
            "seniority": self.seniority,
            "salary_min": self.salary_min,
            "salary_max": self.salary_max,
            "salary_currency": self.salary_currency,
            "source_url": self.source_url,
            "published_at": datetime.combine(self.published_at, time(9, 0), tzinfo=UTC),
        }


class SeedCV(BaseModel):
    title: str
    content: str


class SeedUser(BaseModel):
    email: str
    full_name: str
    cv: SeedCV


class SeedLabels(BaseModel):
    """Relevance labels of the demo CV for the demo offers, by offer slug (evaluation)."""

    description: str
    labels: dict[str, Annotated[int, Field(ge=0, le=2)]]


class SeedData(BaseModel):
    companies: list[SeedCompany]
    offers: list[SeedOffer]
    demo_user: SeedUser
    eval_labels: SeedLabels = SeedLabels(description="", labels={})

    @model_validator(mode="after")
    def _consistent(self) -> "SeedData":
        names = {c.name for c in self.companies}
        unknown = {o.company for o in self.offers} - names
        if unknown:
            raise ValueError(f"Offers reference unknown companies: {sorted(unknown)}")
        slugs = [o.slug for o in self.offers]
        if len(slugs) != len(set(slugs)):
            raise ValueError("Offer slugs must be unique")
        unknown_slugs = set(self.eval_labels.labels) - set(slugs)
        if unknown_slugs:
            raise ValueError(f"Labels reference unknown offers: {sorted(unknown_slugs)}")
        return self


def _read_json(name: str) -> Any:
    text = resources.files("jobradar.seed").joinpath("data", name).read_text(encoding="utf-8")
    return json.loads(text)


def load_seed_data() -> SeedData:
    return SeedData(
        companies=_read_json("companies.json"),
        offers=_read_json("offers.json"),
        demo_user=_read_json("demo_user.json"),
        eval_labels=_read_json("eval_labels.json"),
    )
