from pydantic import BaseModel, Field

from jobradar.schemas.offer import OfferRead


class OfferMatch(BaseModel):
    offer: OfferRead
    similarity: float = Field(description="Cosine similarity between CV and offer, -1..1")


class CvMatches(BaseModel):
    cv_id: int
    items: list[OfferMatch]
