"""Metrics around LLM / embedding providers and worker jobs, without touching their code."""

import functools
import time
from collections.abc import Callable, Coroutine, Sequence
from typing import Any, ParamSpec, TypeVar

from arq import Retry

from jobradar.config import Settings
from jobradar.embeddings import create_embedding_provider
from jobradar.embeddings.base import EmbeddingProvider
from jobradar.llm import create_match_scorer
from jobradar.llm.base import AssessmentResult, MatchScorer
from jobradar.observability.metrics import (
    EMBEDDED_TEXTS,
    LLM_CALL_DURATION,
    LLM_CALLS,
    LLM_COST,
    LLM_TOKENS,
    WORKER_JOB_DURATION,
    WORKER_JOBS,
    llm_cost_usd,
)

P = ParamSpec("P")
T = TypeVar("T")


class InstrumentedScorer:
    """A MatchScorer that counts calls, tokens and the estimated cost."""

    def __init__(
        self, inner: MatchScorer, *, input_usd_per_mtok: float, output_usd_per_mtok: float
    ) -> None:
        self.inner = inner
        self.input_usd_per_mtok = input_usd_per_mtok
        self.output_usd_per_mtok = output_usd_per_mtok

    @property
    def model(self) -> str:
        return self.inner.model

    async def assess(self, cv_text: str, offer_text: str) -> AssessmentResult:
        started = time.perf_counter()
        try:
            result = await self.inner.assess(cv_text, offer_text)
        except Exception:
            LLM_CALLS.labels("assessment", self.model, "error").inc()
            raise
        finally:
            LLM_CALL_DURATION.labels("assessment", self.model).observe(
                time.perf_counter() - started
            )
        LLM_CALLS.labels("assessment", self.model, "ok").inc()
        LLM_TOKENS.labels(self.model, "input").inc(result.input_tokens or 0)
        LLM_TOKENS.labels(self.model, "output").inc(result.output_tokens or 0)
        LLM_COST.labels(self.model).inc(
            llm_cost_usd(
                result.input_tokens,
                result.output_tokens,
                self.input_usd_per_mtok,
                self.output_usd_per_mtok,
            )
        )
        return result

    async def aclose(self) -> None:
        await self.inner.aclose()


class InstrumentedEmbeddingProvider:
    def __init__(self, inner: EmbeddingProvider, *, model: str) -> None:
        self.inner = inner
        self.model = model

    @property
    def dimensions(self) -> int:
        return self.inner.dimensions

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        started = time.perf_counter()
        try:
            vectors = await self.inner.embed(texts)
        except Exception:
            LLM_CALLS.labels("embedding", self.model, "error").inc()
            raise
        finally:
            LLM_CALL_DURATION.labels("embedding", self.model).observe(time.perf_counter() - started)
        LLM_CALLS.labels("embedding", self.model, "ok").inc()
        EMBEDDED_TEXTS.labels(self.model).inc(len(texts))
        return vectors

    async def aclose(self) -> None:
        await self.inner.aclose()


Job = Callable[P, Coroutine[Any, Any, T]]


def instrument_job(name: str) -> Callable[[Job[P, T]], Job[P, T]]:
    """Count and time an arq job; `Retry` counts as "retry", any other exception as "error"."""

    def decorate(job: Job[P, T]) -> Job[P, T]:
        @functools.wraps(job)
        async def wrapper(*args: P.args, **kwargs: P.kwargs) -> T:
            started = time.perf_counter()
            status = "error"
            try:
                result = await job(*args, **kwargs)
                status = "ok"
                return result
            except Retry:
                status = "retry"
                raise
            finally:
                WORKER_JOBS.labels(name, status).inc()
                WORKER_JOB_DURATION.labels(name).observe(time.perf_counter() - started)

        return wrapper

    return decorate


def instrumented_scorer(settings: Settings) -> InstrumentedScorer:
    return InstrumentedScorer(
        create_match_scorer(settings),
        input_usd_per_mtok=settings.llm_price_input_usd_per_mtok,
        output_usd_per_mtok=settings.llm_price_output_usd_per_mtok,
    )


def instrumented_embeddings(settings: Settings) -> InstrumentedEmbeddingProvider:
    model = "fake" if settings.embedding_provider == "fake" else settings.gemini_embedding_model
    return InstrumentedEmbeddingProvider(create_embedding_provider(settings), model=model)
