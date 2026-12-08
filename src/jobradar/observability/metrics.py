"""Prometheus metrics of the API, the worker, LLM calls and job sources.

The API serves them on /metrics; the worker (a separate process) on its own port.
"""

from prometheus_client import Counter, Histogram

HTTP_REQUEST_DURATION = Histogram(
    "jobradar_http_request_duration_seconds",
    "HTTP request duration by route template",
    ["method", "route", "status"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10),
)

WORKER_JOBS = Counter(
    "jobradar_worker_jobs_total",
    "Worker jobs by outcome (ok, retry, error); `task`, since Prometheus owns the `job` label",
    ["task", "status"],
)
WORKER_JOB_DURATION = Histogram(
    "jobradar_worker_job_duration_seconds",
    "Worker job duration",
    ["task"],
    buckets=(0.05, 0.1, 0.5, 1, 2.5, 5, 10, 30, 60, 120, 300, 900, 1800),
)

LLM_CALLS = Counter(
    "jobradar_llm_calls_total",
    "Calls to LLM / embedding providers by outcome (ok, error)",
    ["kind", "model", "status"],
)
LLM_CALL_DURATION = Histogram(
    "jobradar_llm_call_duration_seconds",
    "Duration of calls to LLM / embedding providers",
    ["kind", "model"],
    buckets=(0.1, 0.25, 0.5, 1, 2, 4, 8, 15, 30, 60),
)
LLM_TOKENS = Counter(
    "jobradar_llm_tokens_total", "Tokens reported by the LLM", ["model", "direction"]
)
LLM_COST = Counter(
    "jobradar_llm_cost_usd_total",
    "Estimated LLM cost in USD (prices from JOBRADAR_LLM_PRICE_*)",
    ["model"],
)
EMBEDDED_TEXTS = Counter(
    "jobradar_embedded_texts_total", "Texts sent to the embedding provider", ["model"]
)

FETCH_RUNS = Counter(
    "jobradar_fetch_runs_total",
    "Job source runs by status (ok, stopped, error, skipped)",
    ["source", "status"],
)
FETCH_OFFERS = Counter(
    "jobradar_fetch_offers_total",
    "Offers from job sources by outcome (seen, created, updated, linked, expired, errors)",
    ["source", "outcome"],
)
FETCH_REQUESTS = Counter(
    "jobradar_fetch_requests_total", "HTTP requests made to job sources", ["source"]
)


def record_llm_usage(
    kind: str,
    model: str,
    input_tokens: int | None,
    output_tokens: int | None,
    input_usd_per_mtok: float,
    output_usd_per_mtok: float,
) -> None:
    """One successful LLM call: count it, its tokens and its estimated cost."""
    LLM_CALLS.labels(kind, model, "ok").inc()
    LLM_TOKENS.labels(model, "input").inc(input_tokens or 0)
    LLM_TOKENS.labels(model, "output").inc(output_tokens or 0)
    LLM_COST.labels(model).inc(
        llm_cost_usd(input_tokens, output_tokens, input_usd_per_mtok, output_usd_per_mtok)
    )


def llm_cost_usd(
    input_tokens: int | None,
    output_tokens: int | None,
    input_usd_per_mtok: float,
    output_usd_per_mtok: float,
) -> float:
    return (
        (input_tokens or 0) * input_usd_per_mtok + (output_tokens or 0) * output_usd_per_mtok
    ) / 1_000_000
