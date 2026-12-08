"""schema.org JobPosting (JSON-LD) in offer pages: the format portals publish for search
engines. Parsing it is far more stable than scraping their markup."""

import json
import re
from typing import Any

from jobradar.sources.base import FetchedOffer
from jobradar.sources.normalize import (
    clean,
    html_to_text,
    mentions_poland,
    parse_date,
    salary_range,
    seniority_from,
    technologies_from,
    work_mode_from,
)

_SCRIPT = re.compile(
    r'<script[^>]*type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', re.S | re.I
)


def job_postings(page: str) -> list[dict[str, Any]]:
    """All JobPosting objects in the page (top level, lists and @graph)."""
    found: list[dict[str, Any]] = []

    def visit(node: object) -> None:
        if isinstance(node, list):
            for item in node:
                visit(item)
        elif isinstance(node, dict):
            kind = node.get("@type")
            if kind == "JobPosting" or (isinstance(kind, list) and "JobPosting" in kind):
                found.append(node)
            elif "@graph" in node:
                visit(node["@graph"])

    for match in _SCRIPT.finditer(page):
        try:
            visit(json.loads(match.group(1)))
        except json.JSONDecodeError:
            continue
    return found


def _first(value: object) -> Any:
    return value[0] if isinstance(value, list) and value else value


def _locality(posting: dict[str, Any]) -> tuple[str | None, str | None]:
    place = _first(posting.get("jobLocation")) or {}
    address = place.get("address", {}) if isinstance(place, dict) else {}
    if isinstance(address, str):
        return clean(address, 200), None
    return clean(address.get("addressLocality"), 200), clean(address.get("addressCountry"), 50)


def _salary(posting: dict[str, Any]) -> tuple[int | None, int | None, str | None]:
    salary = _first(posting.get("baseSalary"))
    if not isinstance(salary, dict):
        return None, None, None
    value = salary.get("value")
    if isinstance(value, dict):
        low = value.get("minValue", value.get("value"))
        high = value.get("maxValue", value.get("value"))
        unit = value.get("unitText")
    else:
        low = high = value
        unit = salary.get("unitText")
    try:
        lo, hi = salary_range(
            float(low) if low is not None else None,
            float(high) if high is not None else None,
            str(unit) if unit else None,
        )
    except (TypeError, ValueError):
        return None, None, None
    currency = clean(salary.get("currency"), 3)
    return lo, hi, currency.upper() if currency and len(currency) == 3 else None


def offer_from_posting(posting: dict[str, Any], *, source: str, url: str) -> FetchedOffer | None:
    """A FetchedOffer for an offer in Poland, or None if it is incomplete or abroad."""
    title = clean(posting.get("title"), 200)
    organization = posting.get("hiringOrganization")
    company = clean(
        organization.get("name") if isinstance(organization, dict) else organization, 200
    )
    if not title or not company:
        return None
    city, country = _locality(posting)
    applicants = posting.get("applicantLocationRequirements")
    remote = str(posting.get("jobLocationType", "")).upper() == "TELECOMMUTE"
    if not mentions_poland(country, city, json.dumps(applicants, ensure_ascii=False)):
        return None
    description = html_to_text(posting.get("description"))
    experience = posting.get("experienceRequirements")
    salary_min, salary_max, currency = _salary(posting)
    return FetchedOffer(
        source=source,
        url=url,
        title=title,
        company=company,
        description=description or title,
        work_mode=work_mode_from(remote, title, posting.get("jobLocationType"), description),
        location=city,
        seniority=seniority_from(
            experience.get("description") if isinstance(experience, dict) else experience,
            title,
        ),
        salary_min=salary_min,
        salary_max=salary_max,
        salary_currency=currency if salary_min or salary_max else None,
        technologies=technologies_from(posting.get("skills")),
        published_at=parse_date(posting.get("datePosted")),
        valid_through=parse_date(posting.get("validThrough")),
    )
