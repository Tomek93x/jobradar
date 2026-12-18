"""PoliteClient: the safety rules for fetching, on recorded responses (no network)."""

from collections.abc import Callable
from pathlib import Path

import httpx
import pytest

from jobradar.config import Settings
from jobradar.sources.base import PortalSource, SourceUnavailableError
from jobradar.sources.catalog import CATALOG
from jobradar.sources.http import (
    PoliteClient,
    RequestBudgetExhaustedError,
    RobotsDisallowedError,
    SourceBlockedError,
    SourceHttpError,
)

FIXTURES = Path(__file__).parent / "fixtures" / "sources"
NFJ_ROBOTS = (FIXTURES / "robots" / "nofluffjobs.txt").read_text("utf-8")
CHALLENGE = (FIXTURES / "common" / "cloudflare_challenge.html").read_text("utf-8")

Handler = Callable[[httpx.Request], httpx.Response]


class Recorder:
    """Serves canned responses by path and records every request."""

    def __init__(self, routes: dict[str, httpx.Response]) -> None:
        self.routes = routes
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.routes.get(request.url.path, httpx.Response(404))

    @property
    def paths(self) -> list[str]:
        return [r.url.path for r in self.requests]


class FakeTime:
    def __init__(self) -> None:
        self.now = 1000.0
        self.slept: list[float] = []

    def clock(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds


def html(text: str, status: int = 200, headers: dict[str, str] | None = None) -> httpx.Response:
    return httpx.Response(
        status, text=text, headers={"content-type": "text/html", **(headers or {})}
    )


def make_client(
    recorder: Recorder,
    *,
    check_robots: bool = True,
    max_requests: int = 10,
    fake_time: FakeTime | None = None,
    retries: int = 0,
) -> PoliteClient:
    fake_time = fake_time or FakeTime()
    return PoliteClient(
        "nofluffjobs",
        contact="owner@example.com",
        delay_seconds=5,
        max_requests=max_requests,
        check_robots=check_robots,
        retries=retries,
        backoff_seconds=10,
        transport=httpx.MockTransport(recorder),
        sleep=fake_time.sleep,
        clock=fake_time.clock,
    )


def nfj_routes(**extra: httpx.Response) -> dict[str, httpx.Response]:
    return {"/robots.txt": httpx.Response(200, text=NFJ_ROBOTS), **extra}


# --- identification and cookies ---


async def test_honest_user_agent_with_contact_and_no_cookies() -> None:
    recorder = Recorder(
        nfj_routes(**{"/pl/job/a": html("ok", headers={"set-cookie": "session=abc; Path=/"})})
    )
    async with make_client(recorder) as client:
        await client.get("https://nofluffjobs.com/pl/job/a")
        await client.get("https://nofluffjobs.com/pl/job/a")

    agent = recorder.requests[-1].headers["user-agent"]
    assert agent.startswith("JobRadar/") and "contact: owner@example.com" in agent
    assert "Mozilla" not in agent  # no browser impersonation
    assert all("cookie" not in r.headers for r in recorder.requests)


# --- robots.txt ---


async def test_robots_is_respected_and_read_once_per_run() -> None:
    recorder = Recorder(nfj_routes(**{"/pl/job/a": html("ok")}))
    async with make_client(recorder) as client:
        await client.get("https://nofluffjobs.com/pl/job/a")
        with pytest.raises(RobotsDisallowedError):
            await client.get("https://nofluffjobs.com/pl/posting/a")  # Disallow: /pl/posting/
        with pytest.raises(RobotsDisallowedError):
            await client.get("https://nofluffjobs.com/api/posting")  # Disallow: /api/

    assert recorder.paths == ["/robots.txt", "/pl/job/a"]  # disallowed URLs never requested

    async with make_client(recorder) as next_run:
        await next_run.get("https://nofluffjobs.com/pl/job/a")
    assert recorder.paths.count("/robots.txt") == 2  # every run reads robots.txt again


@pytest.mark.parametrize(
    ("robots", "allowed"),
    [
        (httpx.Response(404), True),  # no robots.txt: allowed
        (httpx.Response(500), False),  # unreachable: complete disallow
        (httpx.Response(200, text="User-agent: *\nDisallow: /"), False),
        (
            httpx.Response(
                200, text="User-agent: JobRadar\nDisallow: /\n\nUser-agent: *\nAllow: /"
            ),
            False,
        ),
    ],
)
async def test_robots_edge_cases(robots: httpx.Response, allowed: bool) -> None:
    recorder = Recorder({"/robots.txt": robots, "/x": html("ok")})
    async with make_client(recorder) as client:
        assert await client.allowed("https://portal.example/x") is allowed


async def test_api_clients_skip_robots_when_configured() -> None:
    recorder = Recorder({"/api/jobs": httpx.Response(200, json={"data": []})})
    async with make_client(recorder, check_robots=False) as client:
        assert await client.get_json("https://api.example/api/jobs") == {"data": []}
    assert recorder.paths == ["/api/jobs"]


# --- pace and budget ---


async def test_waits_between_requests() -> None:
    fake_time = FakeTime()
    recorder = Recorder(nfj_routes(**{"/pl/job/a": html("ok")}))
    async with make_client(recorder, fake_time=fake_time) as client:
        await client.get("https://nofluffjobs.com/pl/job/a")  # robots.txt + page
        fake_time.now += 2  # e.g. parsing took 2 s
        await client.get("https://nofluffjobs.com/pl/job/a")

    assert fake_time.slept == [5, 3]


async def test_request_budget_ends_the_run() -> None:
    recorder = Recorder(nfj_routes(**{"/pl/job/a": html("ok")}))
    async with make_client(recorder, max_requests=2) as client:
        await client.get("https://nofluffjobs.com/pl/job/a")
        with pytest.raises(RequestBudgetExhaustedError):
            await client.get("https://nofluffjobs.com/pl/job/a")
    assert len(recorder.requests) == 2


# --- blocks ---


@pytest.mark.parametrize(
    "response",
    [
        html("Forbidden", 403),
        html("Too many requests", 429),
        html(CHALLENGE, 403),  # recorded Cloudflare challenge
        html(CHALLENGE, 200),  # a challenge served with 200 is still a block
    ],
)
async def test_block_signals_stop_the_source(response: httpx.Response) -> None:
    recorder = Recorder(nfj_routes(**{"/pl/job/a": response}))
    async with make_client(recorder) as client:
        with pytest.raises(SourceBlockedError):
            await client.get("https://nofluffjobs.com/pl/job/a")


async def test_blocked_robots_txt_is_a_block_too() -> None:
    recorder = Recorder({"/robots.txt": html(CHALLENGE, 403)})
    async with make_client(recorder) as client:
        with pytest.raises(SourceBlockedError):
            await client.get("https://theprotocol.it/praca")


async def test_ordinary_page_mentioning_captcha_is_not_a_block() -> None:
    page = '<html><script src="https://www.google.com/recaptcha/api.js"></script>ok</html>'
    recorder = Recorder(nfj_routes(**{"/pl/job/a": html(page)}))
    async with make_client(recorder) as client:
        assert "ok" in await client.get_text("https://nofluffjobs.com/pl/job/a")


async def test_server_errors_are_errors_not_blocks() -> None:
    recorder = Recorder(nfj_routes(**{"/pl/job/a": html("oops", 500)}))
    async with make_client(recorder) as client:
        with pytest.raises(SourceHttpError):
            await client.get("https://nofluffjobs.com/pl/job/a")


# --- retries with backoff ---


class Sequence:
    """Responses for one path, one per request (the last one repeats); an exception is raised."""

    def __init__(self, *responses: httpx.Response | Exception) -> None:
        self.responses = list(responses)
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text=NFJ_ROBOTS)
        self.requests.append(request)
        item = self.responses.pop(0) if len(self.responses) > 1 else self.responses[0]
        if isinstance(item, Exception):
            raise item
        return item


def retrying_client(handler: Sequence, fake_time: FakeTime) -> PoliteClient:
    return PoliteClient(
        "nofluffjobs",
        contact="owner@example.com",
        delay_seconds=5,
        max_requests=10,
        check_robots=True,
        retries=2,
        backoff_seconds=10,
        transport=httpx.MockTransport(handler),
        sleep=fake_time.sleep,
        clock=fake_time.clock,
    )


async def test_transient_server_error_is_retried_after_a_backoff() -> None:
    fake_time = FakeTime()
    handler = Sequence(html("busy", 503), html("ok"))
    async with retrying_client(handler, fake_time) as client:
        assert await client.get_text("https://nofluffjobs.com/pl/job/a") == "ok"
        assert client.requests == 3  # robots.txt + two attempts, all within the budget

    assert len(handler.requests) == 2
    assert fake_time.slept == [5, 10]  # polite delay, then the backoff


async def test_network_errors_are_retried_with_growing_backoff() -> None:
    fake_time = FakeTime()
    handler = Sequence(httpx.ConnectError("down"), httpx.ReadTimeout("slow"), html("ok"))
    async with retrying_client(handler, fake_time) as client:
        assert await client.get_text("https://nofluffjobs.com/pl/job/a") == "ok"

    assert fake_time.slept == [5, 10, 20]


async def test_persistent_server_error_gives_up_after_the_retries() -> None:
    handler = Sequence(html("oops", 500))
    async with retrying_client(handler, FakeTime()) as client:
        with pytest.raises(SourceHttpError, match="HTTP 500"):
            await client.get("https://nofluffjobs.com/pl/job/a")

    assert len(handler.requests) == 3  # first try + 2 retries


@pytest.mark.parametrize("status", [403, 429, 404])
async def test_blocks_and_client_errors_are_never_retried(status: int) -> None:
    handler = Sequence(html("no", status))
    async with retrying_client(handler, FakeTime()) as client:
        with pytest.raises((SourceBlockedError, SourceHttpError)):
            await client.get("https://nofluffjobs.com/pl/job/a")

    assert len(handler.requests) == 1


async def test_sources_retry_with_the_configured_backoff() -> None:
    settings = Settings(_env_file=None, fetch_contact="me@example.com")
    async with DummyPortal(settings).client() as client:
        assert (client.retries, client.backoff_seconds) == (2, 10.0)


# --- environments ---


class DummyPortal(PortalSource):
    info = CATALOG["nofluffjobs"]


@pytest.mark.parametrize("environment", ["local", "production", "test"])
def test_portal_scrapers_run_in_every_environment_with_a_contact(environment: str) -> None:
    settings = Settings(_env_file=None, environment=environment, fetch_contact="me@example.com")
    assert DummyPortal(settings).check_robots


def test_default_environment_is_production() -> None:
    assert Settings(_env_file=None).environment == "production"


def test_portal_scrapers_need_a_contact() -> None:
    with pytest.raises(SourceUnavailableError, match="JOBRADAR_FETCH_CONTACT"):
        DummyPortal(Settings(_env_file=None, environment="local"))
    assert DummyPortal(Settings(_env_file=None, environment="local", fetch_contact="me@x.pl"))


async def test_redirects_are_checked_against_robots_of_the_target() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            if request.url.host == "other.example":
                return httpx.Response(200, text="User-agent: *\nDisallow: /private")
            return httpx.Response(404)
        if request.url.path == "/go":
            return httpx.Response(302, headers={"location": "https://other.example/private/x"})
        return html("ok")

    async with PoliteClient(
        "x",
        contact="c",
        delay_seconds=0,
        max_requests=10,
        check_robots=True,
        transport=httpx.MockTransport(handler),
    ) as client:
        with pytest.raises(RobotsDisallowedError, match=r"other.example/private"):
            await client.get("https://portal.example/go")
