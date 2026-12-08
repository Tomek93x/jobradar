"""Normalisation shared by adapters: text, salary, seniority, location and IT/Poland filters."""

import html
import re
import unicodedata
from datetime import UTC, datetime

from jobradar.models import WorkMode

MAX_DESCRIPTION_CHARS = 8000
MAX_TECHNOLOGIES = 15

_TAGS = re.compile(r"<[^>]+>")
_BLOCK_TAGS = re.compile(r"</?(p|br|li|ul|ol|div|h[1-6])\b[^>]*>", re.I)
_SPACES = re.compile(r"[ \t]+")
_NEWLINES = re.compile(r"\n{3,}")

POLISH_CITIES = (
    "warszawa", "warsaw", "kraków", "krakow", "wrocław", "wroclaw", "gdańsk", "gdansk",
    "gdynia", "sopot", "poznań", "poznan", "łódź", "lodz", "katowice", "lublin", "szczecin",
    "bydgoszcz", "białystok", "bialystok", "rzeszów", "rzeszow", "toruń", "torun", "gliwice",
    "olsztyn", "kielce", "opole", "bielsko-biała", "bielsko-biala", "zielona góra",
)  # fmt: skip
IT_KEYWORDS = (
    "developer", "engineer", "programista", "programmer", "devops", "python", "java", "golang",
    "frontend", "front-end", "backend", "back-end", "fullstack", "full-stack", "data ",
    "software", "qa ", "tester", "test automation", "sre", "cloud", "kubernetes",
    "machine learning",
    "ml ", "ai ", "android", "ios", "mobile", "architect", "security", "analyst", "scrum",
    "product owner", "it ", "sql", "react", "angular", ".net", "c#", "c++", "php", "ruby",
)  # fmt: skip
SENIORITY = {
    "intern": "intern", "trainee": "intern", "stażysta": "intern", "junior": "junior",
    "mid": "mid", "regular": "mid", "medium": "mid", "senior": "senior", "expert": "senior",
    "lead": "lead", "principal": "lead", "manager": "lead", "head": "lead", "staff": "senior",
}  # fmt: skip
HOURS_PER_MONTH = 168


def html_to_text(value: str | None) -> str:
    if not value:
        return ""
    text = _BLOCK_TAGS.sub("\n", value)
    text = html.unescape(_TAGS.sub("", text)).replace("\xa0", " ")
    lines = (_SPACES.sub(" ", line).strip() for line in text.split("\n"))
    return _NEWLINES.sub("\n\n", "\n".join(lines)).strip()[:MAX_DESCRIPTION_CHARS]


def clean(value: object, limit: int) -> str | None:
    if value is None:
        return None
    text = _SPACES.sub(" ", html.unescape(str(value))).strip()
    return text[:limit] or None


def fold(text: str) -> str:
    """Lowercase without diacritics, for matching and fingerprints (ł has no decomposition)."""
    decomposed = unicodedata.normalize("NFKD", text.lower().replace("ł", "l"))
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def seniority_from(*values: object) -> str | None:
    for value in values:
        if not value:
            continue
        for word in re.findall(r"[\wąćęłńóśźż]+", str(value).lower()):
            if word in SENIORITY:
                return SENIORITY[word]
    return None


def mentions_poland(*values: object) -> bool:
    for value in values:
        if not value:
            continue
        text = fold(str(value))
        words = set(re.findall(r"[a-z-]+", text))
        if words & {"poland", "polska", "pol"} or any(fold(city) in text for city in POLISH_CITIES):
            return True
    return False


def looks_like_it(*values: object) -> bool:
    text = " " + " ".join(fold(str(v)) for v in values if v) + " "
    return any(keyword in text for keyword in IT_KEYWORDS)


def monthly(amount: float | None, unit: str | None) -> int | None:
    """Salary per month from an amount in the given unit (hour, day, week, month, year)."""
    if amount is None or amount <= 0:
        return None
    unit = (unit or "month").lower()
    factor = {"hour": HOURS_PER_MONTH, "day": 21, "week": 4.33, "year": 1 / 12}.get(unit, 1)
    return round(amount * factor)


def salary_range(
    low: float | None, high: float | None, unit: str | None
) -> tuple[int | None, int | None]:
    lo, hi = monthly(low, unit), monthly(high, unit)
    if lo is not None and hi is not None and lo > hi:
        lo, hi = hi, lo
    return lo, hi


def parse_date(value: object) -> datetime | None:
    if value is None or value == "":
        return None
    if isinstance(value, int | float):
        return datetime.fromtimestamp(value, UTC)
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def work_mode_from(remote: bool | None, *texts: object) -> WorkMode:
    if remote:
        return WorkMode.REMOTE
    text = fold(" ".join(str(t) for t in texts if t))
    if "hybrid" in text or "hybryd" in text:
        return WorkMode.HYBRID
    if any(word in text for word in ("remote", "zdaln", "telecommute", "fully remote")):
        return WorkMode.REMOTE
    return WorkMode.ONSITE


def technologies_from(values: object) -> list[str]:
    """Skill names from strings, comma-separated text or {"value"/"name": ...} objects."""
    items: list[str] = []
    if isinstance(values, str):
        values = values.split(",")
    if isinstance(values, list):
        for item in values:
            name = item.get("value") or item.get("name") if isinstance(item, dict) else item
            text = clean(name, 50)
            if text and text.lower() not in (i.lower() for i in items):
                items.append(text)
    return items[:MAX_TECHNOLOGIES]
