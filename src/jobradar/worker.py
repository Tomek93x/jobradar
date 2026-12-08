"""arq worker: `arq jobradar.worker.WorkerSettings`."""

import logging
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any, ClassVar

from arq import Retry
from arq.connections import RedisSettings
from arq.cron import CronJob, cron
from arq.worker import Function, func
from prometheus_client import start_http_server

from jobradar.config import get_settings
from jobradar.db.session import get_engine, get_sessionmaker
from jobradar.embeddings import EmbeddingError
from jobradar.embeddings.indexing import embed_pending_cvs, embed_pending_offers
from jobradar.llm.interview import create_question_generator
from jobradar.observability.instrumented import (
    instrument_job,
    instrumented_embeddings,
    instrumented_scorer,
)
from jobradar.observability.logs import configure_logging
from jobradar.queue import ASSESS_MATCH, EMBED_CVS, EMBED_OFFERS, PREPARE_INTERVIEW, ArqJobQueue
from jobradar.services.assessment import assess_pair
from jobradar.services.fx import refresh_from_nbp
from jobradar.services.guests import purge_expired_guest_data
from jobradar.services.ingest import run_enabled_sources
from jobradar.services.interview import prepare_interview
from jobradar.services.report import run_daily_reports
from jobradar.skills.extraction import extract_offer_skills
from jobradar.skills.normalizer import create_tag_normalizer

logger = logging.getLogger(__name__)

RETRY_BASE_DELAY_SECONDS = 15


async def startup(ctx: dict[str, Any]) -> None:
    settings = get_settings()
    configure_logging(settings.log_format, settings.log_level)
    if settings.worker_metrics_port:
        start_http_server(settings.worker_metrics_port)
    ctx["provider"] = instrumented_embeddings(settings)
    ctx["scorer"] = instrumented_scorer(settings)
    ctx["normalizer"] = create_tag_normalizer(settings)
    ctx["interviewer"] = create_question_generator(settings)
    ctx["sessionmaker"] = get_sessionmaker()


async def shutdown(ctx: dict[str, Any]) -> None:
    await ctx["provider"].aclose()
    await ctx["scorer"].aclose()
    await ctx["normalizer"].aclose()
    await ctx["interviewer"].aclose()
    await get_engine().dispose()


async def _run(ctx: dict[str, Any], embed: Any, ids: Sequence[int] | None) -> int:
    try:
        async with ctx["sessionmaker"]() as session:
            written: int = await embed(session, ctx["provider"], ids=ids)
            return written
    except EmbeddingError as exc:
        if exc.retryable:
            # Linear backoff: 15s, 30s, 45s, ... until WorkerSettings.max_tries.
            raise Retry(defer=ctx["job_try"] * RETRY_BASE_DELAY_SECONDS) from exc
        raise


@instrument_job(EMBED_OFFERS)
async def embed_offers(ctx: dict[str, Any], offer_ids: list[int] | None = None) -> int:
    """Embed offers without a vector; `offer_ids=None` means all of them."""
    return await _run(ctx, embed_pending_offers, offer_ids)


@instrument_job(EMBED_CVS)
async def embed_cvs(ctx: dict[str, Any], cv_ids: list[int] | None = None) -> int:
    """Embed CVs without a vector; `cv_ids=None` means all of them."""
    return await _run(ctx, embed_pending_cvs, cv_ids)


@instrument_job(ASSESS_MATCH)
async def assess_match(
    ctx: dict[str, Any], cv_id: int, offer_id: int, reservation_id: int
) -> int | None:
    """LLM assessment of one CV-offer pair; returns the stored score.

    Not retried by arq: the scorer already retries transient errors, and a failed job releases
    its quota reservation, so the user can simply click again.
    """
    async with ctx["sessionmaker"]() as session:
        match = await assess_pair(
            session,
            ctx["scorer"],
            cv_id=cv_id,
            offer_id=offer_id,
            reservation_id=reservation_id,
        )
        return match.llm_score if match is not None else None


@instrument_job(PREPARE_INTERVIEW)
async def prepare_interview_job(
    ctx: dict[str, Any], cv_id: int, offer_id: int, reservation_id: int
) -> int:
    """10 likely interview questions for a CV-offer pair; not retried (quota released)."""
    async with ctx["sessionmaker"]() as session:
        prep = await prepare_interview(
            session, ctx["interviewer"], get_settings(), cv_id=cv_id, offer_id=offer_id,
            reservation_id=reservation_id, now=datetime.now(UTC),
        )  # fmt: skip
        return prep.id if prep is not None else 0


@instrument_job("purge_guests")
async def purge_guests(ctx: dict[str, Any]) -> int:
    """GDPR: delete guest CVs past their 24 h lifetime and per-IP usage older than 24 h."""
    async with ctx["sessionmaker"]() as session:
        stats = await purge_expired_guest_data(session)
    if stats.guests or stats.usage_rows:
        logger.info("Purged %d expired guests, %d usage rows", stats.guests, stats.usage_rows)
    return stats.guests


@instrument_job("fetch_offers")
async def fetch_offers(ctx: dict[str, Any]) -> int:
    """Hourly: run every enabled job source (scrapers only with JOBRADAR_ENVIRONMENT=local)."""
    async with ctx["sessionmaker"]() as session:
        runs = await run_enabled_sources(session, get_settings(), ArqJobQueue(ctx["redis"]))
    return sum(run.created for run in runs)


@instrument_job("refresh_exchange_rates")
async def refresh_exchange_rates(ctx: dict[str, Any]) -> str:
    """Daily NBP table A (salaries in PLN); on failure the last stored rates stay in use."""
    async with ctx["sessionmaker"]() as session:
        return (await refresh_from_nbp(session, get_settings())).value


@instrument_job("extract_skills")
async def extract_skills(ctx: dict[str, Any]) -> int:
    """Canonical technologies of new/changed offers (dictionary; LLM for unknown tags)."""
    total = 0
    async with ctx["sessionmaker"]() as session:
        while done := await extract_offer_skills(session, ctx["normalizer"], get_settings()):
            total += done
    return total


@instrument_job("daily_report")
async def daily_report(ctx: dict[str, Any]) -> int:
    """Once a day: new offers above each user's threshold + tracker follow-up reminders."""
    async with ctx["sessionmaker"]() as session:
        reports = await run_daily_reports(session, get_settings(), datetime.now(UTC))
    return len(reports)


class WorkerSettings:
    functions: ClassVar[list[Function]] = [
        func(embed_offers, name=EMBED_OFFERS),
        func(embed_cvs, name=EMBED_CVS),
        func(assess_match, name=ASSESS_MATCH, max_tries=1, timeout=120),
        func(prepare_interview_job, name=PREPARE_INTERVIEW, max_tries=1, timeout=180),
    ]
    # Every 15 minutes (and at startup): a guest CV lives at most 24 h + 15 min.
    cron_jobs: ClassVar[list[CronJob]] = [
        cron(purge_guests, minute=set(range(0, 60, 15)), run_at_startup=True, unique=True),
        # Hourly, one source after another (with polite delays this takes a few minutes).
        cron(fetch_offers, minute={5}, unique=True, timeout=1800),
        # NBP publishes table A around noon Warsaw time; cached for the day in the database.
        cron(refresh_exchange_rates, hour={11, 15}, minute={30}, run_at_startup=True, unique=True),
        cron(extract_skills, minute={25}, run_at_startup=True, unique=True, timeout=1800),
        cron(daily_report, hour={get_settings().report_hour_utc}, minute={0}, unique=True),
    ]
    on_startup = startup
    on_shutdown = shutdown
    redis_settings = RedisSettings.from_dsn(get_settings().redis_url)
    max_tries = 5
