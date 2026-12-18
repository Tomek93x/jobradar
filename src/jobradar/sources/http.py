"""A deliberately polite HTTP client for job sources.

Every rule from CLAUDE.md ("Zasady pobierania ofert") is enforced here, so adapters cannot
forget one: honest User-Agent with a contact, no cookies, robots.txt fetched on every run,
a pause between requests, a request budget, and an immediate stop on 403, 429 or a CAPTCHA.
"""

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from http.cookiejar import CookieJar, DefaultCookiePolicy
from urllib.parse import urlsplit

import httpx

from jobradar import __version__
from jobradar.sources.robots import RobotsTxt

logger = logging.getLogger(__name__)

ROBOTS_TOKEN = "JobRadar"
BLOCK_STATUSES = {403, 429}
MAX_REDIRECTS = 5
# Markers of bot challenges / CAPTCHA pages (lowercase). Kept specific: ordinary pages may
# load a CAPTCHA script for their contact forms, which must not count as a block.
CHALLENGE_MARKERS = (
    "cf-chl-",
    "/cdn-cgi/challenge-platform",
    "<title>just a moment",
    "<title>attention required",
    "captcha-delivery.com",
    "px-captcha",
    "please verify you are a human",
)


# Server-side hiccups worth another try (with backoff); anything else is final.
RETRY_STATUSES = frozenset({500, 502, 503, 504})


class SourceBlockedError(Exception):
    """The source refused us (403, 429, CAPTCHA): stop now and disable it until tomorrow."""


class RobotsDisallowedError(Exception):
    """robots.txt does not allow this URL: the adapter must not fetch it."""


class RequestBudgetExhaustedError(Exception):
    """The per-run request limit is reached: end the run normally."""


class SourceHttpError(Exception):
    """Unexpected HTTP failure (5xx, timeout): the run ends with an error, not a block."""


def user_agent(contact: str | None) -> str:
    """Honest identification: our name, purpose and how to reach the operator."""
    contact_part = f"; contact: {contact}" if contact else ""
    return (
        f"{ROBOTS_TOKEN}/{__version__} (private job search tool; respects robots.txt{contact_part})"
    )


def _no_cookies() -> CookieJar:
    return CookieJar(policy=DefaultCookiePolicy(allowed_domains=[]))


class PoliteClient:
    def __init__(
        self,
        source: str,
        *,
        contact: str | None,
        delay_seconds: float,
        max_requests: int,
        check_robots: bool,
        retries: int = 0,
        backoff_seconds: float = 10.0,
        transport: httpx.AsyncBaseTransport | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.source = source
        self.user_agent = user_agent(contact)
        self.delay_seconds = delay_seconds
        self.max_requests = max_requests
        self.check_robots = check_robots
        # Transient failures (network errors, 500/502/503/504) are retried this many times,
        # waiting backoff_seconds, then twice as long, ... Blocks (403/429) are never retried.
        self.retries = retries
        self.backoff_seconds = backoff_seconds
        self.requests = 0  # counted against the budget (robots.txt included)
        self._sleep = sleep
        self._clock = clock
        self._last_request: float | None = None
        self._robots: dict[str, RobotsTxt] = {}
        self._http = httpx.AsyncClient(
            headers={"User-Agent": self.user_agent, "Accept-Language": "pl,en;q=0.8"},
            cookies=_no_cookies(),
            follow_redirects=False,
            timeout=30,
            transport=transport,
        )

    async def aclose(self) -> None:
        await self._http.aclose()

    async def __aenter__(self) -> "PoliteClient":
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.aclose()

    # --- public API ---

    async def get_text(self, url: str, params: dict[str, str] | None = None) -> str:
        response = await self.get(url, params)
        return response.text

    async def get_json(self, url: str, params: dict[str, str] | None = None) -> object:
        response = await self.get(url, params)
        try:
            return response.json()
        except ValueError as exc:
            raise SourceHttpError(f"{url}: odpowiedź nie jest JSON-em") from exc

    async def get(self, url: str, params: dict[str, str] | None = None) -> httpx.Response:
        # Redirects are followed by hand, so robots.txt is checked for every hop (a redirect
        # may lead to another host with its own rules).
        for _ in range(MAX_REDIRECTS + 1):
            if self.check_robots and not await self.allowed(url):
                raise RobotsDisallowedError(f"robots.txt zabrania: {url}")
            response = await self._request(url, params)
            if not response.is_redirect:
                break
            url, params = str(response.url.join(response.headers["location"])), None
        else:
            raise SourceHttpError(f"za dużo przekierowań: {url}")
        self._raise_for_block(response)
        if response.status_code >= 400:
            raise SourceHttpError(f"HTTP {response.status_code} dla {url}")
        return response

    async def allowed(self, url: str) -> bool:
        """robots.txt verdict for `url`, fetched once per host and run (i.e. on every run)."""
        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        if origin not in self._robots:
            self._robots[origin] = await self._load_robots(origin)
        return self._robots[origin].can_fetch(ROBOTS_TOKEN, url)

    # --- internals ---

    async def _load_robots(self, origin: str) -> RobotsTxt:
        response = await self._request(f"{origin}/robots.txt", None, follow_redirects=True)
        self._raise_for_block(response)  # 403/429/CAPTCHA on robots.txt: blocked
        if response.status_code >= 500:
            return RobotsTxt(disallow_all=True)  # unreachable: complete disallow (RFC 9309)
        if response.status_code >= 400:
            return RobotsTxt(allow_all=True)  # no robots.txt: everything is allowed
        return RobotsTxt.parse(response.text)

    async def _request(
        self, url: str, params: dict[str, str] | None, *, follow_redirects: bool = False
    ) -> httpx.Response:
        """One GET, retried with exponential backoff on transient failures; every attempt
        counts against the request budget."""
        for attempt in range(self.retries + 1):
            if attempt:
                backoff = self.backoff_seconds * 2 ** (attempt - 1)
                logger.info("%s: retry %s of %s in %.0f s", self.source, attempt, url, backoff)
                await self._sleep(backoff)
            try:
                response = await self._send(url, params, follow_redirects)
            except SourceHttpError:
                if attempt == self.retries:
                    raise
                continue
            if response.status_code not in RETRY_STATUSES or attempt == self.retries:
                return response
        raise AssertionError("unreachable")  # pragma: no cover

    async def _send(
        self, url: str, params: dict[str, str] | None, follow_redirects: bool
    ) -> httpx.Response:
        if self.requests >= self.max_requests:
            raise RequestBudgetExhaustedError(f"limit {self.max_requests} zapytań na uruchomienie")
        if self._last_request is not None:
            wait = self.delay_seconds - (self._clock() - self._last_request)
            if wait > 0:
                await self._sleep(wait)
        self.requests += 1
        try:
            response = await self._http.get(url, params=params, follow_redirects=follow_redirects)
        except httpx.HTTPError as exc:
            raise SourceHttpError(f"{url}: {exc!r}") from exc
        finally:
            self._last_request = self._clock()
            self._http.cookies.clear()  # belt and braces: the jar already rejects cookies
        logger.debug("%s GET %s -> %s", self.source, url, response.status_code)
        return response

    def _raise_for_block(self, response: httpx.Response) -> None:
        if response.status_code in BLOCK_STATUSES:
            raise SourceBlockedError(f"HTTP {response.status_code} z {response.url}")
        content_type = response.headers.get("content-type", "")
        if "html" in content_type or "text/plain" in content_type:
            head = response.text[:20_000].lower()
            marker = next((m for m in CHALLENGE_MARKERS if m in head), None)
            if marker is not None:
                raise SourceBlockedError(f"strona z CAPTCHA/wyzwaniem ({marker}) z {response.url}")
