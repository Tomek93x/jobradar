"""Screenshots of the running app for the README (desktop and phone).

Usage (app running, e.g. `docker compose up`, demo data seeded and embedded):
    pip install -e ".[screenshots]"   # Playwright; uses the installed Google Chrome
    python scripts/screenshots.py [--base-url http://localhost:8000] [--out docs/screenshots]

Logs in as the demo user and shows only demo data ("Wszystkie (z demo)"), so no fetched
offer ends up in the public README. "Oceń AI" and the interview questions come from the
cache on repeated runs (no LLM quota spent); when the LLM is unavailable, that part of the
screenshot is skipped with a warning. Tracker entries created for the screenshot are
deleted at the end. Every page is checked for horizontal overflow on a phone.
"""

import argparse
import asyncio
import re
from pathlib import Path

from playwright.async_api import Browser, BrowserContext, Page, async_playwright

VIEWPORTS = {
    "desktop": {"width": 1280, "height": 860},
    "mobile": {"width": 390, "height": 844},  # iPhone 12-15
}
DEMO = "offers=all"  # demo offers only in the matches; fetched ones stay out of the README
TRACKER_DEMO = [  # offer title -> kanban column for the tracker screenshot
    ("Python Developer (FastAPI, PostgreSQL)", "interview"),
    ("Backend Engineer (Python)", "applied"),
    ("AI Integration Developer", "applied"),
    ("LLM Application Engineer", "saved"),
    ("Senior Python Backend Developer", "rejected"),
]
LLM_TIMEOUT_MS = 90_000


class Shots:
    def __init__(self, out: Path, name: str) -> None:
        self.out, self.name = out, name

    async def save(self, label: str, page: Page, *, full_page: bool = True) -> None:
        await check_width(page, self.name)
        path = self.out / f"{label}-{self.name}.png"
        await page.screenshot(path=str(path), full_page=full_page)
        print("saved", path)


async def check_width(page: Page, name: str) -> None:
    """Nothing may overflow horizontally (checked on every page, in both viewports)."""
    overflow = await page.evaluate(
        "document.documentElement.scrollWidth - document.documentElement.clientWidth"
    )
    if overflow > 0:
        raise SystemExit(f"{name}: {page.url} overflows horizontally by {overflow}px")


async def click_and_wait(page: Page, button: str, selector: str, what: str) -> None:
    locator = page.get_by_role("button", name=button)
    if not await locator.count():
        return  # already cached and shown
    await locator.first.click()
    try:
        await page.wait_for_selector(selector, timeout=LLM_TIMEOUT_MS)
    except Exception:
        print(f"warning: {what} not available (LLM quota?), screenshot without it")


async def offer_ids(page: Page, base_url: str, cv_id: str) -> dict[str, int]:
    """Demo offer ids by title, from the matches page links."""
    await page.goto(f"{base_url}/app/cvs/{cv_id}?{DEMO}")
    ids: dict[str, int] = {}
    for link in await page.locator(".offer-card h3 a").all():
        href = await link.get_attribute("href") or ""
        match = re.search(r"/offers/(\d+)", href)
        if match:
            ids.setdefault((await link.inner_text()).strip(), int(match.group(1)))
    return ids


async def fill_tracker(context: BrowserContext, base_url: str, ids: dict[str, int]) -> list[int]:
    """Track a few demo offers in different columns; returns the entries created here."""
    created = []
    for title, status in TRACKER_DEMO:
        if title not in ids:
            continue
        response = await context.request.post(
            f"{base_url}/app/tracker/offers/{ids[title]}", max_redirects=0
        )
        entry = int(response.headers["location"].rstrip("/").rsplit("/", 1)[1])
        created.append(entry)
        if status != "saved":
            await context.request.post(
                f"{base_url}/app/tracker/{entry}/status", form={"status": status}
            )
    return created


async def capture(browser: Browser, base_url: str, out: Path, name: str) -> None:
    mobile = name == "mobile"
    context = await browser.new_context(
        viewport=VIEWPORTS[name],  # type: ignore[arg-type]
        device_scale_factor=2 if mobile else 1,
        is_mobile=mobile,
        has_touch=mobile,
        locale="pl-PL",
    )
    page = await context.new_page()
    shots = Shots(out, name)

    await page.goto(base_url)
    await shots.save("landing", page, full_page=not mobile)

    await page.get_by_role("button", name="Wypróbuj demo").first.click()
    await page.wait_for_url("**/app/cvs/*")
    cv_id = re.search(r"/app/cvs/(\d+)", page.url).group(1)  # type: ignore[union-attr]
    ids = await offer_ids(page, base_url, cv_id)
    await page.wait_for_selector(".offer-card")
    await shots.save("matches", page, full_page=False)

    await page.locator(".offer-card h3 a").first.click()
    await page.wait_for_url("**/offers/*")
    await click_and_wait(page, "Oceń AI", ".assessment-score", "AI assessment")
    await page.locator("#assessment-section").scroll_into_view_if_needed()
    await shots.save("offer", page)
    if not mobile:
        await click_and_wait(page, "Przygotuj pytania", ".interview-questions", "interview prep")
        if await page.locator(".interview-questions").count():
            await page.locator(".interview-questions details").first.evaluate("d => d.open = true")
            await page.locator("#interview-section").screenshot(
                path=str(out / f"interview-{name}.png")
            )
            print("saved", out / f"interview-{name}.png")

    pages = [
        ("search", "/app/offers?source=manual&q=backend+python+kubernetes"),  # demo source
        ("market", f"/app/market?{DEMO}&days=180"),
        ("gaps", f"/app/cvs/{cv_id}/gaps?{DEMO}"),
        ("labels", f"/app/cvs/{cv_id}/labels?{DEMO}"),
    ]
    for label, path in pages:
        await page.goto(base_url + path)
        if label == "market":
            await page.wait_for_timeout(800)  # Chart.js draws after DOMContentLoaded
        if mobile:
            await check_width(page, name)
        else:
            await shots.save(label, page, full_page=label in ("market", "gaps"))

    created = await fill_tracker(context, base_url, ids)
    try:
        await page.goto(f"{base_url}/app/tracker")
        if mobile:
            await check_width(page, name)
        else:
            await shots.save("tracker", page, full_page=False)
    finally:
        for entry in created:
            await context.request.post(f"{base_url}/app/tracker/{entry}/delete")
    await context.close()


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://localhost:8000")
    parser.add_argument("--out", type=Path, default=Path("docs/screenshots"))
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(channel="chrome")
        try:
            for name in VIEWPORTS:
                await capture(browser, args.base_url.rstrip("/"), args.out, name)
        finally:
            await browser.close()


if __name__ == "__main__":
    asyncio.run(main())
