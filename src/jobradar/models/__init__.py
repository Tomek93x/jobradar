"""ORM models. Importing this package registers every table on Base.metadata."""

from jobradar.models.application import Application, ApplicationEvent, ApplicationStatus
from jobradar.models.company import Company
from jobradar.models.cv import CV
from jobradar.models.exchange_rate import ExchangeRate
from jobradar.models.fetch_run import FetchRun
from jobradar.models.interview import InterviewPrepResult
from jobradar.models.llm_usage import LlmUsage
from jobradar.models.match import MatchResult
from jobradar.models.offer import PUBLIC_SOURCES, SIMPLE_TS_CONFIG, JobOffer, WorkMode
from jobradar.models.offer_link import OfferLink
from jobradar.models.relevance import Relevance, RelevanceLabel
from jobradar.models.report import DailyReport
from jobradar.models.tech_alias import TechAlias
from jobradar.models.user import User
from jobradar.models.vector import EMBEDDING_DIM

__all__ = [
    "CV",
    "EMBEDDING_DIM",
    "PUBLIC_SOURCES",
    "SIMPLE_TS_CONFIG",
    "Application",
    "ApplicationEvent",
    "ApplicationStatus",
    "Company",
    "DailyReport",
    "ExchangeRate",
    "FetchRun",
    "InterviewPrepResult",
    "JobOffer",
    "LlmUsage",
    "MatchResult",
    "OfferLink",
    "Relevance",
    "RelevanceLabel",
    "TechAlias",
    "User",
    "WorkMode",
]
