"""Screenshots of the running app for the README (desktop and phone).

Usage (app running, e.g. `docker compose up`):
    pip install playwright            # uses the installed Google Chrome, no browser download
    python scripts/screenshots.py [--base-url http://localhost:8000] [--out docs/screenshots]

Logs in as the demo user, opens the CV matches and the best offer, clicks "Oceń AI" and
waits for the assessment (served from cache on repeated runs, so the LLM quota is not spent).
"""

import argparse
import asyncio
from pathlib import Path

from playwright.async_api import Browser, Page, async_playwright

VIEWPORTS = {
    "desktop": {"width": 1280, "height": 860},
    "mobile": {"width": 390, "height": 844},  # iPhone 12-15
}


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

    async def shot(label: str, target: Page, full_page: bool = True) -> None:
        path = out / f"{label}-{name}.png"
        await target.screenshot(path=str(path), full_page=full_page)
        print("saved", path)

    await page.goto(base_url)
    await shot("landing", page, full_page=not mobile)

    await page.get_by_role("button", name="Wypróbuj demo").first.click()
    await page.wait_for_url("**/app/cvs/*")
    await page.wait_for_selector(".offer-card")
    await shot("matches", page, full_page=False)

    await page.locator(".offer-card h3 a").first.click()
    await page.wait_for_url("**/offers/*")
    button = page.get_by_role("button", name="Oceń AI")
    if await button.count():
        await button.click()
        await page.wait_for_selector(".assessment-score", timeout=90_000)
    await page.locator("#assessment-section").scroll_into_view_if_needed()
    await shot("offer", page)

    # Width check: nothing may overflow horizontally on a phone.
    overflow = await page.evaluate(
        "document.documentElement.scrollWidth - document.documentElement.clientWidth"
    )
    if overflow > 0:
        raise SystemExit(f"{name}: page overflows horizontally by {overflow}px")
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
