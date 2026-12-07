"""ORM models. Importing this package registers every table on Base.metadata."""

from jobradar.models.company import Company
from jobradar.models.cv import CV
from jobradar.models.match import MatchResult
from jobradar.models.offer import JobOffer, WorkMode
from jobradar.models.user import User
from jobradar.models.vector import EMBEDDING_DIM

__all__ = ["CV", "EMBEDDING_DIM", "Company", "JobOffer", "MatchResult", "User", "WorkMode"]
