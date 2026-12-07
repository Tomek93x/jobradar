from datetime import datetime

from pydantic import BaseModel

from jobradar.schemas.offer import OfferRead


class AssessmentRead(BaseModel):
    score: int
    strengths: list[str]
    gaps: list[str]
    rationale: str
    model: str
    scored_at: datetime
    cached: bool


class AssessedMatchRead(BaseModel):
    offer: OfferRead
    similarity: float
    # None when the LLM call for this offer failed (other offers may still be assessed).
    assessment: AssessmentRead | None


class QuotaRead(BaseModel):
    limit: int
    used: int
    remaining: int


class AssessedMatches(BaseModel):
    cv_id: int
    items: list[AssessedMatchRead]
    quota: QuotaRead
