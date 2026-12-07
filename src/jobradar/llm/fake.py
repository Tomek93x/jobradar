import re

from jobradar.llm.base import AssessmentResult, MatchAssessment

_TOKEN = re.compile(r"\w+", re.UNICODE)

# Small skill vocabulary, enough for believable offline strengths/gaps.
SKILLS = [
    "python",
    "fastapi",
    "django",
    "flask",
    "postgresql",
    "sql",
    "redis",
    "kafka",
    "docker",
    "kubernetes",
    "helm",
    "terraform",
    "aws",
    "gcp",
    "airflow",
    "dbt",
    "spark",
    "pandas",
    "pytorch",
    "mlflow",
    "pgvector",
    "celery",
    "arq",
    "pytest",
    "mypy",
    "react",
    "go",
]


class FakeMatchScorer:
    """Deterministic, offline scorer for tests and local development.

    Score = share of the offer's known skills present in the CV.
    """

    def __init__(self, model: str = "fake-scorer") -> None:
        self._model = model
        self.calls: list[tuple[str, str]] = []

    @property
    def model(self) -> str:
        return self._model

    async def assess(self, cv_text: str, offer_text: str) -> AssessmentResult:
        self.calls.append((cv_text, offer_text))
        cv_tokens = set(_TOKEN.findall(cv_text.lower()))
        offer_skills = [s for s in SKILLS if s in set(_TOKEN.findall(offer_text.lower()))]
        matched = [s for s in offer_skills if s in cv_tokens]
        missing = [s for s in offer_skills if s not in cv_tokens]
        score = round(100 * len(matched) / len(offer_skills)) if offer_skills else 50
        assessment = MatchAssessment(
            score=score,
            strengths=[f"CV mentions {s}" for s in matched[:5]],
            gaps=[f"CV does not mention {s}" for s in missing[:5]],
            rationale=f"{len(matched)} of {len(offer_skills)} required skills found in the CV.",
        )
        return AssessmentResult(
            assessment=assessment,
            model_version=self._model,
            input_tokens=len(cv_text) // 4,
            output_tokens=50,
        )

    async def aclose(self) -> None:
        return None
