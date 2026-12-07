"""Command line interface: `jobradar <command>`."""

import argparse
import asyncio
from collections.abc import Sequence

from arq import create_pool
from arq.connections import RedisSettings

from jobradar.config import get_settings
from jobradar.db.session import get_engine, get_sessionmaker
from jobradar.embeddings import create_embedding_provider
from jobradar.embeddings.indexing import (
    embed_pending_cvs,
    embed_pending_offers,
    reset_embeddings,
)
from jobradar.queue import EMBED_CVS, EMBED_OFFERS
from jobradar.seed import load_seed_data, seed_database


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
    provider = create_embedding_provider(get_settings())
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
    return parser


def main(argv: Sequence[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    if args.command == "seed":
        asyncio.run(_seed())
    elif args.command == "embed":
        if args.reset:
            asyncio.run(_reset_embeddings())
        asyncio.run(_embed_sync() if args.sync else _embed_enqueue())


if __name__ == "__main__":
    main()
