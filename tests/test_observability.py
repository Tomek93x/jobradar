"""Prometheus metrics, JSON logs with request ids, and instrumentation of providers and jobs."""

import json
import logging
from typing import Any

import pytest
from arq import Retry
from httpx import AsyncClient
from prometheus_client import REGISTRY
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncSession

from jobradar.config import Settings
from jobradar.embeddings import FakeEmbeddingProvider
from jobradar.llm import FakeMatchScorer, LLMError
from jobradar.llm.base import AssessmentResult
from jobradar.observability.instrumented import (
    InstrumentedEmbeddingProvider,
    InstrumentedScorer,
    instrument_job,
)
from jobradar.observability.logs import JsonFormatter, configure_logging, request_id_var
from jobradar.observability.metrics import llm_cost_usd
from jobradar.services.ingest import run_source
from tests.conftest import FakeJobQueue


def sample(name: str, **labels: str) -> float:
    return REGISTRY.get_sample_value(name, labels) or 0.0


# --- logs ---


def test_json_log_line_has_request_id_and_extra_fields() -> None:
    record = logging.LogRecord("jobradar.x", logging.INFO, __file__, 1, "hi %s", ("you",), None)
    record.duration_ms = 12.5
    token = request_id_var.set("abc123")
    try:
        entry = json.loads(JsonFormatter().format(record))
    finally:
        request_id_var.reset(token)
    assert entry["message"] == "hi you" and entry["level"] == "info"
    assert entry["request_id"] == "abc123" and entry["duration_ms"] == 12.5
    assert entry["ts"].endswith("+00:00")


def test_configure_logging_is_idempotent_and_keeps_other_handlers() -> None:
    root = logging.getLogger()
    other = logging.NullHandler()
    root.addHandler(other)
    try:
        configure_logging("json")
        configure_logging("text")
        ours = [h for h in root.handlers if h.get_name() == "jobradar"]
        assert len(ours) == 1 and other in root.handlers
    finally:
        root.removeHandler(other)


# --- HTTP: request id, access log, duration metric, /metrics ---


async def test_request_id_header_access_log_and_metric(
    client: AsyncClient, caplog: pytest.LogCaptureFixture
) -> None:
    labels = {"method": "GET", "route": "/health", "status": "200"}
    before = sample("jobradar_http_request_duration_seconds_count", **labels)
    with caplog.at_level(logging.INFO, logger="jobradar.access"):
        response = await client.get("/health")
        reused = await client.get("/health", headers={"X-Request-ID": "trace-42"})
        unsafe = await client.get("/health", headers={"X-Request-ID": "bad\nid"})

    assert len(response.headers["x-request-id"]) == 32
    assert reused.headers["x-request-id"] == "trace-42"
    assert unsafe.headers["x-request-id"] != "bad\nid"
    assert sample("jobradar_http_request_duration_seconds_count", **labels) == before + 3
    access = [r for r in caplog.records if r.name == "jobradar.access"]
    assert access[1].__dict__["status"] == 200 and access[1].__dict__["route"] == "/health"
    assert access[1].__dict__["client_ip"] == "127.0.0.1"  # the test client's address


async def test_unknown_paths_share_one_route_label(client: AsyncClient) -> None:
    labels = {"method": "GET", "route": "unmatched", "status": "404"}
    before = sample("jobradar_http_request_duration_seconds_count", **labels)
    await client.get("/no/such/page/123")
    await client.get("/another/one")
    assert sample("jobradar_http_request_duration_seconds_count", **labels) == before + 2


async def test_metrics_endpoint_open_without_token(client: AsyncClient) -> None:
    response = await client.get("/metrics")
    assert response.status_code == 200
    assert "jobradar_http_request_duration_seconds" in response.text
    assert "jobradar_llm_cost_usd_total" in response.text


async def test_metrics_endpoint_requires_the_token_when_set(
    client: AsyncClient, app_settings: Settings
) -> None:
    app_settings.metrics_token = SecretStr("s3cret")
    assert (await client.get("/metrics")).status_code == 401
    wrong = {"Authorization": "Bearer nope"}
    assert (await client.get("/metrics", headers=wrong)).status_code == 401
    right = {"Authorization": "Bearer s3cret"}
    assert (await client.get("/metrics", headers=right)).status_code == 200


async def test_metrics_leave_the_public_port_when_an_internal_one_is_set(
    client: AsyncClient, app_settings: Settings
) -> None:
    app_settings.api_metrics_port = 9100  # Kubernetes: Prometheus scrapes the pod port
    assert (await client.get("/metrics")).status_code == 404


# --- LLM and embeddings ---


def test_llm_cost() -> None:
    assert llm_cost_usd(1_000_000, 200_000, 0.30, 2.50) == pytest.approx(0.80)
    assert llm_cost_usd(None, None, 0.30, 2.50) == 0


class FailingScorer(FakeMatchScorer):
    async def assess(self, cv_text: str, offer_text: str) -> AssessmentResult:
        raise LLMError("quota", retryable=True)


async def test_instrumented_scorer_counts_calls_tokens_and_cost() -> None:
    scorer = InstrumentedScorer(
        FakeMatchScorer("m-test"), input_usd_per_mtok=1.0, output_usd_per_mtok=10.0
    )
    result = await scorer.assess("Python FastAPI " * 100, "Python developer")

    assert scorer.model == "m-test"
    assert sample("jobradar_llm_calls_total", kind="assessment", model="m-test", status="ok") == 1
    tokens_in = sample("jobradar_llm_tokens_total", model="m-test", direction="input")
    assert tokens_in == result.input_tokens
    assert sample("jobradar_llm_tokens_total", model="m-test", direction="output") == 50
    cost = sample("jobradar_llm_cost_usd_total", model="m-test")
    assert cost == pytest.approx((tokens_in * 1.0 + 50 * 10.0) / 1_000_000)

    failing = InstrumentedScorer(
        FailingScorer("m-fail"), input_usd_per_mtok=1.0, output_usd_per_mtok=1.0
    )
    with pytest.raises(LLMError):
        await failing.assess("cv", "offer")
    labels = {"kind": "assessment", "model": "m-fail", "status": "error"}
    assert sample("jobradar_llm_calls_total", **labels) == 1


async def test_instrumented_embeddings_count_texts() -> None:
    provider = InstrumentedEmbeddingProvider(FakeEmbeddingProvider(), model="emb-test")
    vectors = await provider.embed(["a", "b", "c"])
    assert len(vectors) == 3 and provider.dimensions == len(vectors[0])
    assert sample("jobradar_embedded_texts_total", model="emb-test") == 3
    labels = {"kind": "embedding", "model": "emb-test", "status": "ok"}
    assert sample("jobradar_llm_calls_total", **labels) == 1


# --- worker jobs and job sources ---


async def test_instrument_job_counts_ok_retry_and_error() -> None:
    outcomes: list[Any] = [42, Retry(defer=1), RuntimeError("boom")]

    @instrument_job("test_job")
    async def job(ctx: dict[str, Any]) -> int:
        outcome = outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return int(outcome)

    assert await job({}) == 42
    with pytest.raises(Retry):
        await job({})
    with pytest.raises(RuntimeError):
        await job({})
    for status in ("ok", "retry", "error"):
        assert sample("jobradar_worker_jobs_total", task="test_job", status=status) == 1
    assert sample("jobradar_worker_job_duration_seconds_count", task="test_job") == 3
    assert job.__name__ == "job"  # arq names cron jobs after the function


async def test_source_runs_are_counted(db_session: AsyncSession, app_settings: Settings) -> None:
    before = sample("jobradar_fetch_runs_total", source="no-such-source", status="skipped")
    run = await run_source(db_session, "no-such-source", app_settings, FakeJobQueue())
    assert run.status == "skipped"
    after = sample("jobradar_fetch_runs_total", source="no-such-source", status="skipped")
    assert after == before + 1


# --- Grafana dashboard ---


def test_dashboard_is_generated_and_uses_existing_metrics() -> None:
    import importlib.util
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location(
        "build_dashboard", root / "scripts/build_dashboard.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    stored = json.loads(module.OUT.read_text(encoding="utf-8"))
    assert stored == module.dashboard, "run: python scripts/build_dashboard.py"
    chart_copy = json.loads(module.CHART_COPY.read_text(encoding="utf-8"))
    assert chart_copy == module.dashboard, "run: python scripts/build_dashboard.py"

    exprs = [t["expr"] for p in stored["panels"] for t in p.get("targets", [])]
    used = {m for e in exprs for m in re.findall(r"jobradar_[a-z_]+", e)}
    suffixes = {"counter": ["_total"], "histogram": ["_bucket", "_count", "_sum"]}
    known = {
        metric.name + suffix
        for metric in REGISTRY.collect()
        for suffix in suffixes.get(metric.type, [""])
    }
    assert used and used <= known, used - known
