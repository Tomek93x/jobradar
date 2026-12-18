"""RFC 9309 robots.txt matching on the files recorded from the portals (2026-12-08)."""

from pathlib import Path

import pytest

from jobradar.sources.robots import RobotsTxt

ROBOTS = Path(__file__).parent / "fixtures" / "sources" / "robots"


def load(name: str) -> RobotsTxt:
    return RobotsTxt.parse((ROBOTS / f"{name}.txt").read_text("utf-8"))


@pytest.mark.parametrize(
    ("site", "url", "allowed"),
    [
        # No Fluff Jobs: "Allow: /" first, then specific disallows (longest match wins).
        ("nofluffjobs", "https://nofluffjobs.com/pl/job/python-dev-acme-warszawa", True),
        ("nofluffjobs", "https://nofluffjobs.com/pl/backend?page=2", True),
        ("nofluffjobs", "https://nofluffjobs.com/pl/Python?page=2", True),  # listing in use
        ("nofluffjobs", "https://nofluffjobs.com/pl/posting/ABC", False),
        ("nofluffjobs", "https://nofluffjobs.com/api/search/posting", False),
        ("nofluffjobs", "https://nofluffjobs.com/pl/job/job/x", False),  # */job/job/*
        # Just Join IT: wildcard pattern and a blocked API.
        ("justjoinit", "https://justjoin.it/job-offer/acme-python-developer-warszawa", True),
        ("justjoinit", "https://justjoin.it/oferty-pracy/python,warszawa", False),
        ("justjoinit", "https://justjoin.it/oferty-pracy/python", True),
        ("justjoinit", "https://justjoin.it/api/offers", False),
        ("justjoinit", "https://justjoin.it/sitemaps/active-jobs.xml", True),
        # Pracuj.pl allows everyone but AI training crawlers by name.
        ("pracuj", "https://www.pracuj.pl/praca/python-developer,oferta,1", True),
        # APIs whose robots.txt disallows crawling of the API paths.
        ("remotive", "https://remotive.com/api/remote-jobs", False),
        ("adzuna_api", "https://api.adzuna.com/v1/api/jobs/pl/search/1", False),
        ("arbeitnow", "https://www.arbeitnow.com/api/job-board-api", True),
    ],
)
def test_recorded_robots_files(site: str, url: str, allowed: bool) -> None:
    assert load(site).can_fetch("JobRadar", url) is allowed


def test_named_group_overrides_star() -> None:
    robots = load("pracuj")
    assert not robots.can_fetch("ClaudeBot", "https://www.pracuj.pl/praca")
    assert robots.can_fetch("JobRadar", "https://www.pracuj.pl/praca")


def test_rules_semantics() -> None:
    robots = RobotsTxt.parse(
        "User-agent: *\nDisallow: /private\nAllow: /private/ok\nDisallow: /*.pdf$\nDisallow:\n"
    )
    assert not robots.can_fetch("JobRadar", "https://x.pl/private/a")
    assert robots.can_fetch("JobRadar", "https://x.pl/private/ok/1")  # longer allow wins
    assert not robots.can_fetch("JobRadar", "https://x.pl/cv.pdf")
    assert robots.can_fetch("JobRadar", "https://x.pl/cv.pdf?download=1")  # $ anchors the end
    assert robots.can_fetch("JobRadar", "https://x.pl/anything")


def test_tie_between_allow_and_disallow_goes_to_allow() -> None:
    robots = RobotsTxt.parse("User-agent: *\nDisallow: /page\nAllow: /page\n")
    assert robots.can_fetch("JobRadar", "https://x.pl/page")
