from typing import Annotated, Protocol

from pydantic import BaseModel, Field


class LLMError(Exception):
    """The LLM call failed; `retryable` marks transient failures (429, 5xx, network)."""

    def __init__(self, message: str, *, retryable: bool = False) -> None:
        super().__init__(message)
        self.retryable = retryable


Point = Annotated[str, Field(min_length=1, max_length=300)]


class MatchAssessment(BaseModel):
    """Structured verdict on how well a CV fits an offer. Validated before it is stored."""

    score: int = Field(ge=0, le=100)
    strengths: list[Point] = Field(max_length=5)
    gaps: list[Point] = Field(max_length=5)
    rationale: str = Field(min_length=1, max_length=1000)


class AssessmentResult(BaseModel):
    assessment: MatchAssessment
    model_version: str
    input_tokens: int | None = None
    output_tokens: int | None = None


class MatchScorer(Protocol):
    @property
    def model(self) -> str:
        """Configured model name; part of the cache key."""
        ...

    async def assess(self, cv_text: str, offer_text: str) -> AssessmentResult: ...

    async def aclose(self) -> None: ...
