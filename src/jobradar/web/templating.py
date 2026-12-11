from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from fastapi.templating import Jinja2Templates

from jobradar import __version__
from jobradar.services.fx import PLN, to_pln
from jobradar.services.tracker import STATUS_LABELS
from jobradar.sources.catalog import source_label

WEB_DIR = Path(__file__).parent
STATIC_DIR = WEB_DIR / "static"

templates = Jinja2Templates(directory=WEB_DIR / "templates")
templates.env.globals["app_version"] = __version__
templates.env.globals["github_url"] = "https://github.com/Tomek93x/jobradar"


def format_salary(
    salary_min: int | None, salary_max: int | None, currency: str | None
) -> str | None:
    if salary_min is None and salary_max is None:
        return None

    def fmt(value: int) -> str:
        return f"{value:,}".replace(",", "\u00a0")  # 24 000 (non-breaking space)

    cur = f" {currency}" if currency else ""
    if salary_min is not None and salary_min == salary_max:
        return f"{fmt(salary_min)}{cur}"
    if salary_min is not None and salary_max is not None:
        return f"{fmt(salary_min)}\u2013{fmt(salary_max)}{cur}"
    if salary_min is not None:
        return f"od {fmt(salary_min)}{cur}"
    assert salary_max is not None
    return f"do {fmt(salary_max)}{cur}"


def format_salary_pln(
    salary_min: int | None,
    salary_max: int | None,
    currency: str | None,
    rates: dict[str, Decimal],
) -> str | None:
    """Approximate PLN range for a foreign-currency salary (NBP average rate), else None."""
    if currency is None or currency.upper() == PLN:
        return None
    low, high = to_pln(salary_min, currency, rates), to_pln(salary_max, currency, rates)
    if low is None and high is None:
        return None
    return "\u2248\u00a0" + (format_salary(low, high, PLN) or "")


WORK_MODE_LABELS = {"remote": "zdalnie", "hybrid": "hybrydowo", "onsite": "stacjonarnie"}

templates.env.globals["format_salary"] = format_salary
templates.env.globals["format_salary_pln"] = format_salary_pln
templates.env.globals["status_labels"] = STATUS_LABELS
templates.env.globals["source_label"] = source_label
templates.env.globals["work_mode_label"] = lambda mode: WORK_MODE_LABELS.get(str(mode), str(mode))


def time_left(moment: datetime | None, now: datetime | None = None) -> str:
    """Rough Polish duration until `moment`, e.g. "23 h 40 min" or "5 min"."""
    if moment is None:
        return ""
    minutes = max(int(((moment - (now or datetime.now(UTC))).total_seconds() + 59) // 60), 0)
    hours, minutes = divmod(minutes, 60)
    if hours == 0:
        return f"{minutes} min"
    return f"{hours} h {minutes} min" if minutes else f"{hours} h"


templates.env.globals["time_left"] = time_left

RUN_STATUS_LABELS = {
    "ok": "ok",
    "running": "w toku",
    "stopped": "zatrzymane",
    "skipped": "pominięte",
    "error": "błąd",
}
templates.env.globals["run_status_label"] = lambda status: RUN_STATUS_LABELS.get(status, status)
