"""Command line interface: `jobradar <command>`."""

import argparse
import asyncio
from collections.abc import Sequence

from jobradar.db.session import get_engine, get_sessionmaker
from jobradar.seed import load_seed_data, seed_database


async def _seed() -> None:
    try:
        async with get_sessionmaker()() as session:
            stats = await seed_database(session, load_seed_data())
    finally:
        await get_engine().dispose()
    print(f"Seed finished: {stats}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="jobradar", description="JobRadar management commands")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("seed", help="Load demo companies, offers and the demo user (idempotent)")
    return parser


def main(argv: Sequence[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    if args.command == "seed":
        asyncio.run(_seed())


if __name__ == "__main__":
    main()
