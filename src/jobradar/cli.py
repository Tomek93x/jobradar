"""Command line interface: `jobradar <command>`."""

import argparse
import asyncio
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

from arq import create_pool
from arq.connections import RedisSettings

from jobradar.config import get_settings
from jobradar.db.readiness import head_revision, wait_for_database
from jobradar.db.session import get_engine, get_sessionmaker
from jobradar.embeddings.indexing import (
    embed_pending_cvs,
    embed_pending_offers,
    reset_embeddings,
)
from jobradar.llm import LLMError
from jobradar.models import CV
from jobradar.observability.instrumented import instrumented_embeddings, instrumented_scorer
from jobradar.queue import EMBED_CVS, EMBED_OFFERS, ArqJobQueue
from jobradar.seed import load_seed_data, seed_database
from jobradar.services.assessment import QuotaExceededError, QuotaSubject, assess_top_matches
from jobradar.services.evaluation import (
    LLM_RERANK,
    evaluate,
    labelled_cvs,
    render_markdown,
    write_report,
)
from jobradar.services.fx import latest_rates, refresh_from_nbp
from jobradar.services.ingest import run_source
from jobradar.skills.extraction import extract_offer_skills, reset_offer_skills
from jobradar.skills.normalizer import create_tag_normalizer
from jobradar.sources.registry import statuses


async def _seed() -> None:
    try:
        async with get_sessionmaker()() as session:
            stats = await seed_database(session, load_seed_data())
    finally:
        await get_engine().dispose()
    print(f"Seed finished: {stats}")


async def _reset_embeddings() -> None:
    try:
        async with get_sessionmaker()() as session:
            offers, cvs = await reset_embeddings(session)
    finally:
        await get_engine().dispose()
    print(f"Cleared embeddings of {offers} offers and {cvs} CVs")


async def _embed_sync() -> None:
    provider = instrumented_embeddings(get_settings())
    try:
        async with get_sessionmaker()() as session:
            offers = await embed_pending_offers(session, provider)
            cvs = await embed_pending_cvs(session, provider)
    finally:
        await provider.aclose()
        await get_engine().dispose()
    print(f"Embedded {offers} offers and {cvs} CVs")


async def _embed_enqueue() -> None:
    redis = await create_pool(RedisSettings.from_dsn(get_settings().redis_url))
    try:
        await redis.enqueue_job(EMBED_OFFERS)
        await redis.enqueue_job(EMBED_CVS)
    finally:
        await redis.aclose()
    print("Enqueued embedding jobs for all offers and CVs without a vector")


async def _fetch(source: str, force: bool) -> None:
    settings = get_settings()
    redis = await create_pool(RedisSettings.from_dsn(settings.redis_url))
    try:
        async with get_sessionmaker()() as session:
            run = await run_source(session, source, settings, ArqJobQueue(redis), force=force)
    finally:
        await redis.aclose()
        await get_engine().dispose()
    print(
        f"{source}: {run.status}"
        + (f" ({run.stop_reason})" if run.stop_reason else "")
        + f"; requests {run.requests}, seen {run.offers_seen}, new {run.created},"
        f" updated {run.updated}, linked {run.linked}, expired {run.expired}, errors {run.errors}"
    )


async def _rates() -> None:
    try:
        async with get_sessionmaker()() as session:
            status = await refresh_from_nbp(session, get_settings())
            rates = await latest_rates(session)
    finally:
        await get_engine().dispose()
    shown = ", ".join(f"{c} {rates[c]}" for c in ("EUR", "USD", "GBP", "CHF") if c in rates)
    print(f"NBP table A: {status.value}; {len(rates)} currencies stored ({shown})")


async def _skills(reset: bool) -> None:
    settings = get_settings()
    normalizer = create_tag_normalizer(settings)
    total = 0
    try:
        async with get_sessionmaker()() as session:
            if reset:
                print(f"Cleared skills of {await reset_offer_skills(session)} offers")
            while done := await extract_offer_skills(session, normalizer, settings):
                total += done
    finally:
        await normalizer.aclose()
        await get_engine().dispose()
    print(f"Extracted technologies of {total} offers")


# LLM calls made by `jobradar eval --assess` are recorded under their own quota key.
EVAL_QUOTA = QuotaSubject(key="cli:eval", user_id=None, limit=1000)


async def _eval(assess: bool, output: Path | None) -> None:
    settings = get_settings()
    scorer = instrumented_scorer(settings)
    try:
        async with get_sessionmaker()() as session:
            if assess:
                for cv_id in await labelled_cvs(session):
                    cv = await session.get(CV, cv_id)
                    assert cv is not None
                    try:
                        await assess_top_matches(
                            session, scorer, cv, limit=LLM_RERANK, subject=EVAL_QUOTA,
                            max_concurrency=settings.llm_max_concurrency, private=True,
                        )  # fmt: skip
                    except (LLMError, QuotaExceededError) as exc:
                        await session.rollback()
                        print(f"CV {cv_id}: LLM unavailable ({str(exc)[:80]}), stored scores only")
                        continue
                    print(f"Assessed the top {LLM_RERANK} matches of CV {cv_id}")
            report = await evaluate(session, scorer.model)
    finally:
        await scorer.aclose()
        await get_engine().dispose()
    table = render_markdown(report, generated=datetime.now(UTC).strftime("%Y-%m-%d"))
    print(table)
    if output is not None:
        write_report(output, table)
        print(f"Written to {output}")


async def _wait_for_db(migrated: bool, wait_seconds: float) -> None:
    engine = get_engine()
    try:
        expected = head_revision() if migrated else None
        await wait_for_database(engine, expected_revision=expected, wait_seconds=wait_seconds)
    finally:
        await engine.dispose()
    print("Database ready" + (" and migrated" if migrated else ""))


def _list_sources() -> None:
    settings = get_settings()
    print(f"JOBRADAR_ENVIRONMENT={settings.environment}")
    for status in statuses(settings):
        state = "available" if status.available else f"unavailable: {status.reason}"
        enabled = "enabled " if status.enabled else "disabled"
        print(f"  {status.info.name:<12} {status.info.kind.value:<6} {enabled} {state}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="jobradar", description="JobRadar management commands")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("seed", help="Load demo companies, offers and the demo user (idempotent)")
    embed = commands.add_parser("embed", help="Compute missing embeddings for offers and CVs")
    embed.add_argument(
        "--sync",
        action="store_true",
        help="Compute in this process instead of enqueueing jobs for the arq worker",
    )
    embed.add_argument(
        "--reset",
        action="store_true",
        help="Clear ALL stored vectors first (after changing provider or model)",
    )
    fetch = commands.add_parser("fetch", help="Fetch job offers from one source now")
    fetch.add_argument("--source", help="Source name, e.g. nofluffjobs (see --list)")
    fetch.add_argument("--list", action="store_true", help="Show sources and their status")
    fetch.add_argument(
        "--force",
        action="store_true",
        help="Ignore the minimum interval between runs (never a block after 403/429/CAPTCHA)",
    )
    commands.add_parser("rates", help="Refresh NBP exchange rates (at most once a day)")
    skills = commands.add_parser("skills", help="Extract canonical technologies of offers")
    skills.add_argument(
        "--reset", action="store_true", help="Re-extract all offers (after a dictionary change)"
    )
    evaluation = commands.add_parser(
        "eval", help="nDCG@10 and P@5 of the rankings against the manual relevance labels"
    )
    evaluation.add_argument(
        "--assess",
        action="store_true",
        help=f"First assess the top {LLM_RERANK} embedding matches of each labelled CV with "
        "the LLM (cached pairs cost nothing)",
    )
    evaluation.add_argument(
        "--output",
        type=Path,
        help="Write the table into this Markdown file (e.g. docs/evaluation.md)",
    )
    wait = commands.add_parser(
        "wait-for-db", help="Wait until the database answers (init containers in Kubernetes)"
    )
    wait.add_argument(
        "--migrated", action="store_true", help="Also wait until it is at the newest migration"
    )
    wait.add_argument("--timeout", type=float, default=300, help="Seconds (default 300)")
    return parser


def main(argv: Sequence[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    if args.command == "seed":
        asyncio.run(_seed())
    elif args.command == "embed":
        if args.reset:
            asyncio.run(_reset_embeddings())
        asyncio.run(_embed_sync() if args.sync else _embed_enqueue())
    elif args.command == "skills":
        asyncio.run(_skills(args.reset))
    elif args.command == "wait-for-db":
        try:
            asyncio.run(_wait_for_db(args.migrated, args.timeout))
        except TimeoutError as exc:
            raise SystemExit(f"Database not ready: {exc}") from exc
    elif args.command == "eval":
        asyncio.run(_eval(args.assess, args.output))
    elif args.command == "rates":
        asyncio.run(_rates())
    elif args.command == "fetch":
        if args.list or not args.source:
            _list_sources()
        else:
            asyncio.run(_fetch(args.source.lower(), args.force))


if __name__ == "__main__":
    main()
