from pathlib import Path

from fastapi.templating import Jinja2Templates

from jobradar import __version__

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
    if salary_min is not None and salary_max is not None:
        return f"{fmt(salary_min)}\u2013{fmt(salary_max)}{cur}"
    if salary_min is not None:
        return f"od {fmt(salary_min)}{cur}"
    assert salary_max is not None
    return f"do {fmt(salary_max)}{cur}"


WORK_MODE_LABELS = {"remote": "zdalnie", "hybrid": "hybrydowo", "onsite": "stacjonarnie"}

templates.env.globals["format_salary"] = format_salary
templates.env.globals["work_mode_label"] = lambda mode: WORK_MODE_LABELS.get(str(mode), str(mode))
