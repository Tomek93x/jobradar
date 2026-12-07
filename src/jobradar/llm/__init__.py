"""LLM assessment of CV-to-offer fit behind a provider-agnostic interface."""

from jobradar.config import Settings
from jobradar.llm.base import AssessmentResult, LLMError, MatchAssessment, MatchScorer
from jobradar.llm.fake import FakeMatchScorer
from jobradar.llm.gemini import GeminiMatchScorer


def create_match_scorer(settings: Settings) -> MatchScorer:
    if settings.llm_provider == "fake":
        return FakeMatchScorer()
    if settings.gemini_api_key is None:
        raise ValueError("JOBRADAR_GEMINI_API_KEY must be set when JOBRADAR_LLM_PROVIDER=gemini")
    return GeminiMatchScorer(
        settings.gemini_api_key.get_secret_value(),
        model=settings.gemini_llm_model,
        thinking_budget=settings.gemini_llm_thinking_budget,
    )


__all__ = [
    "AssessmentResult",
    "FakeMatchScorer",
    "GeminiMatchScorer",
    "LLMError",
    "MatchAssessment",
    "MatchScorer",
    "create_match_scorer",
]
