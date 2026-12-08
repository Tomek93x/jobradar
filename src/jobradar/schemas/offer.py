from datetime import datetime
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, model_validator

from jobradar.models import PUBLIC_SOURCES, WorkMode

Title = Annotated[str, Field(min_length=1, max_length=200)]
Salary = Annotated[int, Field(ge=0)]
Currency = Annotated[str, Field(pattern=r"^[A-Z]{3}$", description="ISO 4217 code, e.g. PLN")]
SourceUrl = Annotated[HttpUrl, Field(max_length=1000)]


def check_salary_range(salary_min: int | None, salary_max: int | None) -> None:
    if salary_min is not None and salary_max is not None and salary_min > salary_max:
        raise ValueError("salary_min must not be greater than salary_max")


class CompanyRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    website: str | None


class OfferCreate(BaseModel):
    company_id: int
    title: Title
    description: str = Field(min_length=1)
    location: str | None = Field(default=None, max_length=200)
    work_mode: WorkMode
    seniority: str | None = Field(default=None, max_length=50)
    salary_min: Salary | None = None
    salary_max: Salary | None = None
    salary_currency: Currency | None = None
    source_url: SourceUrl | None = None
    published_at: datetime | None = None

    @model_validator(mode="after")
    def _salary_range(self) -> Self:
        check_salary_range(self.salary_min, self.salary_max)
        return self


class OfferUpdate(BaseModel):
    """Partial update: only fields present in the request body are changed."""

    title: Title | None = None
    description: str | None = Field(default=None, min_length=1)
    location: str | None = Field(default=None, max_length=200)
    work_mode: WorkMode | None = None
    seniority: str | None = Field(default=None, max_length=50)
    salary_min: Salary | None = None
    salary_max: Salary | None = None
    salary_currency: Currency | None = None
    source_url: SourceUrl | None = None
    published_at: datetime | None = None

    @model_validator(mode="after")
    def _not_null_required_fields(self) -> Self:
        for name in ("title", "description", "work_mode"):
            if name in self.model_fields_set and getattr(self, name) is None:
                raise ValueError(f"{name} cannot be null")
        return self


class OfferRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    company: CompanyRead
    title: str
    # None for offers fetched from job sources: their text is used only for embeddings.
    description: str | None
    location: str | None
    work_mode: WorkMode
    seniority: str | None
    salary_min: int | None
    salary_max: int | None
    salary_currency: str | None
    source_url: str | None
    published_at: datetime | None
    source: str
    technologies: list[str]
    expired_at: datetime | None
    created_at: datetime
    updated_at: datetime

    @model_validator(mode="after")
    def _hide_fetched_description(self) -> Self:
        if self.source not in PUBLIC_SOURCES:
            self.description = None
        return self


class OfferPage(BaseModel):
    items: list[OfferRead]
    total: int
    limit: int
    offset: int
