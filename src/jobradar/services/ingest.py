"""Running a job source: store new offers, update changed ones, link duplicates, expire gone ones.

One run of one source:
1. skip it if it is disabled (blocked earlier today), too soon after the last run, or cannot
   run (no adapter, missing keys/contact): recorded with the reason;
2. fetch offers politely (see sources.http) and upsert each one:
   - a known URL: refresh last_seen_at; rewrite and re-embed only if the content changed,
   - an unknown URL of an offer already stored from another portal (same fingerprint): add a
     link to the existing record instead of a duplicate,
   - otherwise: a new offer;
3. on 403/429/CAPTCHA: stop at once and disable the source until midnight (Polish time);
4. mark fetched offers that were not seen for a while (or are past validThrough) as expired;
5. enqueue embeddings for new and changed offers only.
"""

import hashlib
import json
import logging
import re
from collections.abc import Callable
from dataclasses import asdict
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from jobradar.config import Settings
from jobradar.models import PUBLIC_SOURCES, Company, FetchRun, JobOffer, OfferLink
from jobradar.observability.metrics import FETCH_OFFERS, FETCH_REQUESTS, FETCH_RUNS
from jobradar.queue import EMBED_OFFERS, JobQueue
from jobradar.sources.base import (
    BaseSource,
    FetchedOffer,
    SourceNotConfiguredError,
    SourceUnavailableError,
)
from jobradar.sources.http import (
    PoliteClient,
    RequestBudgetExhaustedError,
    RobotsDisallowedError,
    SourceBlockedError,
    SourceHttpError,
)
from jobradar.sources.normalize import fold
from jobradar.sources.registry import create_source, enabled_names

logger = logging.getLogger(__name__)

POLISH_TIME = ZoneInfo("Europe/Warsaw")
# An offer not seen on any of its portals for this long is considered gone.
STALE_AFTER = timedelta(days=3)
# Known offers confirmed this recently are not fetched again (only marked as still listed).
RECENTLY_SEEN = timedelta(hours=24)

_LEGAL_FORMS = re.compile(
    r"\b(sp\.?\s*z\s*o\.?\s*o|s\.?\s*a|sp\.?\s*j|sp\.?\s*k|gmbh|ltd|inc|llc|s\.?\s*r\.?\s*o)\b\.?"
)
_NON_WORD = re.compile(r"[^a-z0-9]+")
_CITY_ALIASES = {"warsaw": "warszawa", "cracow": "krakow"}

ClientFactory = Callable[[BaseSource], PoliteClient]


def next_polish_midnight(now: datetime) -> datetime:
    tomorrow = now.astimezone(POLISH_TIME).date() + timedelta(days=1)
    return datetime.combine(tomorrow, time.min, POLISH_TIME).astimezone(UTC)


def fingerprint(company: str, title: str, location: str | None) -> str:
    """Same company, title and city => the same offer, whichever portal it comes from."""
    company_key = _NON_WORD.sub(" ", _LEGAL_FORMS.sub(" ", fold(company))).strip()
    title_key = _NON_WORD.sub(" ", fold(title)).strip()
    city = _NON_WORD.sub(" ", fold((location or "").split(",")[0])).strip()
    city = _CITY_ALIASES.get(city, city)
    return hashlib.sha256(f"{company_key}|{title_key}|{city}".encode()).hexdigest()


def content_hash(offer: FetchedOffer) -> str:
    data = asdict(offer)
    data.pop("source")
    data.pop("url")
    return hashlib.sha256(json.dumps(data, default=str, sort_keys=True).encode()).hexdigest()


async def _company(session: AsyncSession, name: str) -> Company:
    existing = await session.scalar(select(Company).where(func.lower(Company.name) == name.lower()))
    if existing is not None:
        return existing
    company = Company(name=name)
    session.add(company)
    await session.flush()
    return company


def _apply(offer: JobOffer, fetched: FetchedOffer, digest: str) -> None:
    offer.title = fetched.title
    offer.description = fetched.description
    offer.location = fetched.location
    offer.work_mode = fetched.work_mode
    offer.seniority = fetched.seniority
    offer.salary_min = fetched.salary_min
    offer.salary_max = fetched.salary_max
    offer.salary_currency = fetched.salary_currency
    offer.technologies = fetched.technologies
    offer.published_at = fetched.published_at
    offer.valid_through = fetched.valid_through
    offer.content_hash = digest
    offer.embedding = None  # re-embedded by the worker
    offer.skills = None  # re-extracted by the worker


class Ingest:
    """Upserts of one run; counts what happened and which offers need an embedding."""

    def __init__(self, session: AsyncSession, run: FetchRun, now: datetime) -> None:
        self.session = session
        self.run = run
        self.now = now
        self.to_embed: list[int] = []

    async def mark_seen(self, url: str) -> None:
        link = await self.session.scalar(select(OfferLink).where(OfferLink.url == url))
        if link is not None:
            link.last_seen_at = self.now
            await self.session.execute(
                update(JobOffer)
                .where(JobOffer.id == link.offer_id)
                .values(last_seen_at=self.now, expired_at=None)
            )

    async def upsert(self, fetched: FetchedOffer) -> None:
        digest = content_hash(fetched)
        link = await self.session.scalar(
            select(OfferLink)
            .options(selectinload(OfferLink.offer))
            .where(OfferLink.url == fetched.url)
        )
        if link is not None:
            offer = link.offer
            link.last_seen_at = self.now
            if offer.content_hash != digest and offer.source == fetched.source:
                _apply(offer, fetched, digest)
                self.run.updated += 1
                self.to_embed.append(offer.id)
            offer.last_seen_at, offer.expired_at = self.now, None
            return

        fp = fingerprint(fetched.company, fetched.title, fetched.location)
        duplicate = await self.session.scalar(
            select(JobOffer)
            .where(
                JobOffer.fingerprint == fp,
                JobOffer.expired_at.is_(None),
                JobOffer.source.not_in(PUBLIC_SOURCES),
            )
            .order_by(JobOffer.id)
            .limit(1)
        )
        if duplicate is not None:
            self.session.add(
                OfferLink(
                    offer_id=duplicate.id,
                    source=fetched.source,
                    url=fetched.url,
                    first_seen_at=self.now,
                    last_seen_at=self.now,
                )
            )
            duplicate.last_seen_at = self.now
            self.run.linked += 1
            return

        offer = JobOffer(
            company=await _company(self.session, fetched.company),
            source=fetched.source,
            source_url=fetched.url,
            fingerprint=fp,
            last_seen_at=self.now,
        )
        _apply(offer, fetched, digest)
        offer.links = [
            OfferLink(
                source=fetched.source,
                url=fetched.url,
                first_seen_at=self.now,
                last_seen_at=self.now,
            )
        ]
        self.session.add(offer)
        await self.session.flush()
        self.run.created += 1
        self.to_embed.append(offer.id)


async def expire_stale_offers(session: AsyncSession, now: datetime) -> int:
    """Fetched offers past validThrough or unseen for STALE_AFTER are marked as expired."""
    result = await session.execute(
        update(JobOffer)
        .where(
            JobOffer.source.not_in(PUBLIC_SOURCES),
            JobOffer.expired_at.is_(None),
            or_(JobOffer.valid_through < now, JobOffer.last_seen_at < now - STALE_AFTER),
        )
        .values(expired_at=now)
    )
    return int(result.rowcount or 0)  # type: ignore[attr-defined]


async def _skip_reason(
    session: AsyncSession, name: str, min_interval: timedelta | None, now: datetime, force: bool
) -> str | None:
    disabled = await session.scalar(
        select(func.max(FetchRun.disabled_until)).where(FetchRun.source == name)
    )
    if disabled is not None and disabled > now:
        return f"wyłączone po blokadzie do {disabled.astimezone(POLISH_TIME):%Y-%m-%d %H:%M}"
    if min_interval is not None and not force and await _too_soon(session, name, min_interval, now):
        return "za wcześnie od poprzedniego uruchomienia"
    return None


async def _too_soon(
    session: AsyncSession, name: str, min_interval: timedelta, now: datetime
) -> bool:
    last = await session.scalar(
        select(func.max(FetchRun.started_at)).where(
            FetchRun.source == name, FetchRun.status.in_(("ok", "stopped", "error"))
        )
    )
    return last is not None and last > now - min_interval


def record_run_metrics(run: FetchRun) -> None:
    FETCH_RUNS.labels(run.source, run.status).inc()
    FETCH_REQUESTS.labels(run.source).inc(run.requests or 0)
    for outcome in ("offers_seen", "created", "updated", "linked", "expired", "errors"):
        count = getattr(run, outcome) or 0
        FETCH_OFFERS.labels(run.source, outcome.removeprefix("offers_")).inc(count)


async def run_source(
    session: AsyncSession,
    name: str,
    settings: Settings,
    queue: JobQueue,
    *,
    force: bool = False,
    client_factory: ClientFactory | None = None,
    now: datetime | None = None,
) -> FetchRun:
    """One run of one source, recorded in fetch_runs (committed). Never raises for source
    problems: they end up in the run's status and stop_reason."""
    now = now or datetime.now(UTC)
    run = FetchRun(source=name, started_at=now, status="running")
    session.add(run)

    source: BaseSource | None = None
    try:
        source = create_source(name, settings)
    except (SourceUnavailableError, ValueError) as exc:
        reason: str | None = str(exc)
    else:
        reason = await _skip_reason(session, name, source.min_interval, now, force)
    if source is None or reason is not None:
        run.status, run.stop_reason, run.finished_at = "skipped", reason, now
        await session.commit()
        record_run_metrics(run)
        logger.info("Source %s skipped: %s", name, reason)
        return run
    await session.commit()

    ingest = Ingest(session, run, now)
    known = set(
        (
            await session.execute(
                select(OfferLink.url).where(
                    OfferLink.source == name, OfferLink.last_seen_at > now - RECENTLY_SEEN
                )
            )
        ).scalars()
    )
    http = client_factory(source) if client_factory else source.client()
    run.status = "ok"
    try:
        async with http:
            async for item in source.fetch(http, known):
                run.offers_seen += 1
                try:
                    async with session.begin_nested():
                        if isinstance(item, str):
                            await ingest.mark_seen(item)
                        else:
                            await ingest.upsert(item)
                except Exception:
                    run.errors += 1
                    logger.exception("Source %s: could not store %s", name, item)
    except RequestBudgetExhaustedError as exc:
        run.stop_reason = f"limit stron: {exc}"
    except SourceBlockedError as exc:
        run.status, run.stop_reason = "stopped", f"blokada: {exc}"
        run.disabled_until = next_polish_midnight(now)
        logger.warning("Source %s blocked us, disabled until %s: %s", name, run.disabled_until, exc)
    except RobotsDisallowedError as exc:
        run.status, run.stop_reason = "stopped", str(exc)
        logger.warning("Source %s: %s", name, exc)
    except SourceHttpError as exc:
        run.status, run.stop_reason = "error", str(exc)
        run.errors += 1
        logger.warning("Source %s failed: %s", name, exc)
    except Exception as exc:  # an adapter bug must not lose the run record
        run.status, run.stop_reason = "error", f"błąd adaptera: {exc!r}"
        run.errors += 1
        logger.exception("Source %s crashed", name)
    finally:
        run.requests = http.requests

    run.expired = await expire_stale_offers(session, now)
    run.finished_at = datetime.now(UTC)
    await session.commit()
    if ingest.to_embed:
        await queue.enqueue(EMBED_OFFERS, sorted(set(ingest.to_embed)))
    record_run_metrics(run)
    logger.info(
        "Source %s: %s (%s new, %s updated, %s linked, %s expired, %s errors)",
        name, run.status, run.created, run.updated, run.linked, run.expired, run.errors,
    )  # fmt: skip
    return run


async def run_enabled_sources(
    session: AsyncSession,
    settings: Settings,
    queue: JobQueue,
    *,
    client_factory: ClientFactory | None = None,
    now: datetime | None = None,
) -> list[FetchRun]:
    """Every source enabled in JOBRADAR_FETCH_SOURCES, one after another (the hourly job).

    Passed over without a recorded run, so they do not fill the run history:
    - a source still waiting for its credentials (e.g. Adzuna keys), so it can be enabled ahead
      of time;
    - a source whose interval has not passed yet (portals run every few hours, see
      PORTAL_INTERVAL).
    A failing source ends up as an "error" run and never stops the others."""
    runs = []
    for name in enabled_names(settings):
        try:
            source = create_source(name, settings)
        except SourceNotConfiguredError as exc:
            logger.info("Source %s not configured yet: %s", name, exc)
            continue
        except (SourceUnavailableError, ValueError):
            pass  # recorded as a skipped run below
        else:
            if await _too_soon(session, name, source.min_interval, now or datetime.now(UTC)):
                logger.debug("Source %s: interval of %s not passed yet", name, source.min_interval)
                continue
        try:
            runs.append(
                await run_source(
                    session, name, settings, queue, client_factory=client_factory, now=now
                )
            )
        except Exception:  # e.g. the database hiccuped: the remaining sources still run
            await session.rollback()
            logger.exception("Source %s: run failed", name)
    return runs
