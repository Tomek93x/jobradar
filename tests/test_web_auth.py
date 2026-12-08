from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from jobradar.web.templating import format_salary
from tests.factories import make_user_with_cv


async def login_demo(client: AsyncClient) -> None:
    response = await client.post("/demo/login")
    assert response.status_code == 303, response.text


async def test_landing_page_offers_demo_login(client: AsyncClient) -> None:
    response = await client.get("/")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert "Wypróbuj demo" in response.text
    assert 'name="viewport"' in response.text  # mobile


async def test_static_assets_are_served_locally(client: AsyncClient) -> None:
    for path in ("/static/vendor/htmx.min.js", "/static/vendor/pico.min.css", "/static/app.css"):
        assert (await client.get(path)).status_code == 200, path


async def test_demo_login_sets_session_and_redirects(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await make_user_with_cv(db_session)

    response = await client.post("/demo/login")

    assert response.status_code == 303
    assert response.headers["location"].endswith("/app")
    assert "jobradar_session" in response.cookies
    set_cookie = response.headers["set-cookie"].lower()
    assert "httponly" in set_cookie and "samesite=lax" in set_cookie

    dashboard = await client.get("/app", follow_redirects=True)
    assert dashboard.status_code == 200
    assert "Demo User" in dashboard.text
    assert "Wyloguj" in dashboard.text


async def test_landing_links_to_app_when_logged_in(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await make_user_with_cv(db_session)
    await login_demo(client)

    response = await client.get("/")

    assert "Przejdź do dopasowań" in response.text
    assert "Wypróbuj demo" not in response.text


async def test_app_requires_login(client: AsyncClient) -> None:
    response = await client.get("/app")
    assert response.status_code == 303
    assert response.headers["location"].endswith("/")


async def test_logout_clears_session(client: AsyncClient, db_session: AsyncSession) -> None:
    await make_user_with_cv(db_session)
    await login_demo(client)

    response = await client.post("/logout")

    assert response.status_code == 303
    assert (await client.get("/app")).status_code == 303


async def test_tampered_session_cookie_is_ignored(client: AsyncClient) -> None:
    client.cookies.set("jobradar_session", "forged-value")
    assert (await client.get("/app")).status_code == 303


async def test_demo_login_without_demo_user_returns_503(client: AsyncClient) -> None:
    assert (await client.post("/demo/login")).status_code == 503


def test_format_salary() -> None:
    nbsp, ndash = chr(0xA0), chr(0x2013)
    assert format_salary(20000, 28000, "PLN") == f"20{nbsp}000{ndash}28{nbsp}000 PLN"
    assert format_salary(5000, None, "EUR") == f"od 5{nbsp}000 EUR"
    assert format_salary(None, 9000, None) == f"do 9{nbsp}000"
    assert format_salary(21000, 21000, "PLN") == f"21{nbsp}000 PLN"  # one amount, not a range
    assert format_salary(None, None, "PLN") is None
