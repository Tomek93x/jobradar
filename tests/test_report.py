"""Daily report: content (threshold, window, reminders), channels, storage and pages."""

import json
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage
from pathlib import Path
from typing import Any, ClassVar

import httpx
import pytest
from httpx import AsyncClient
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from jobradar import worker
from jobradar.config import Settings
from jobradar.models import CV, EMBEDDING_DIM, ApplicationStatus, DailyReport, JobOffer, User
from jobradar.services.report import (
    Channels,
    build_report,
    create_report,
    new_matching_offers,
    run_daily_reports,
    telegram_text,
)
from jobradar.services.tracker import change_status, track_offer
from tests.conftest import login_as
from tests.factories import make_company, make_offer, make_user_with_cv

NOW = datetime(2026, 12, 8, 6, 0, tzinfo=UTC)


def vector(similarity: float) -> list[float]:
    """Unit vector whose cosine similarity to `cv_vector()` is `similarity`."""
    v = [0.0] * EMBEDDING_DIM
    v[0], v[1] = similarity, (1 - similarity**2) ** 0.5
    return v


def cv_vector() -> list[float]:
    v = [0.0] * EMBEDDING_DIM
    v[0] = 1.0
    return v


@pytest.fixture
def settings(app_settings: Settings, tmp_path: Path) -> Settings:
    # Linear 0..1 scale: similarity 0.8 is "80%".
    app_settings.similarity_scale_low, app_settings.similarity_scale_high = 0.0, 1.0
    app_settings.report_min_match = 70
    app_settings.report_dir = str(tmp_path / "reports")
    app_settings.public_base_url = "https://jobradar.example"
    return app_settings


async def user_with_cv(session: AsyncSession, email: str = "demo@example.com") -> CV:
    cv = await make_user_with_cv(session, email=email)
    cv.embedding = cv_vector()
    await session.flush()
    return cv


async def offer(
    session: AsyncSession, title: str, similarity: float, *, age: timedelta = timedelta(hours=2),
    expired: bool = False,
) -> JobOffer:  # fmt: skip
    made = await make_offer(
        session, await make_company(session, name=f"Firma {title}"), title=title,
        embedding=vector(similarity),
    )  # fmt: skip
    made.created_at = NOW - age
    made.expired_at = NOW if expired else None
    await session.flush()
    return made


async def catalogue(session: AsyncSession) -> None:
    await offer(session, "Great <fit>", 0.92)
    await offer(session, "Good fit", 0.75)
    await offer(session, "Weak fit", 0.60)  # below 70%
    await offer(session, "Old great", 0.95, age=timedelta(days=2))  # before the window
    await offer(session, "Expired great", 0.95, expired=True)


async def test_new_offers_above_threshold_within_the_window(
    db_session: AsyncSession, settings: Settings
) -> None:
    cv = await user_with_cv(db_session)
    await catalogue(db_session)

    found = await new_matching_offers(
        db_session, cv.user_id, NOW - timedelta(hours=24), 70, settings, private=True
    )

    assert [(o.offer.title, o.percent) for o in found] == [("Great <fit>", 92), ("Good fit", 75)]
    assert found[0].cv_title == "Backend CV"


async def test_each_offer_once_with_its_best_cv(
    db_session: AsyncSession, settings: Settings
) -> None:
    cv = await user_with_cv(db_session)
    unrelated = [0.0] * EMBEDDING_DIM
    unrelated[2] = 1.0
    second = CV(user_id=cv.user_id, title="Data CV", content="SQL", embedding=unrelated)
    db_session.add(second)
    await offer(db_session, "Both", 0.9)  # 90% for Backend CV, 0% for Data CV
    found = await new_matching_offers(
        db_session, cv.user_id, NOW - timedelta(days=1), 0, settings, private=True
    )
    assert [(o.offer.title, o.cv_title) for o in found] == [("Both", "Backend CV")]


async def test_report_with_reminders_and_user_threshold(
    db_session: AsyncSession, settings: Settings
) -> None:
    cv = await user_with_cv(db_session)
    await catalogue(db_session)
    user = await db_session.get(User, cv.user_id)
    assert user is not None
    user.report_min_match = 90
    applied = await offer(db_session, "Applied long ago", 0.1, age=timedelta(days=20))
    entry, _ = await track_offer(
        db_session, user.id, applied.id, NOW - timedelta(days=10), private=True
    )
    await change_status(db_session, entry, ApplicationStatus.APPLIED, NOW - timedelta(days=9))

    content = await build_report(db_session, user, settings, NOW)

    assert content.threshold == 90
    assert [o.offer.title for o in content.offers] == ["Great <fit>"]
    assert [a.offer.title for a in content.reminders] == ["Applied long ago"]
    text = telegram_text(content, settings)
    assert "Great &lt;fit&gt;" in text and "Applied long ago" in text  # escaped HTML
    assert "https://jobradar.example/app/reports" in text


async def test_without_channels_the_report_is_stored_and_written(
    db_session: AsyncSession, settings: Settings
) -> None:
    cv = await user_with_cv(db_session)
    await catalogue(db_session)
    user = await db_session.get(User, cv.user_id)
    assert user is not None

    report = await create_report(db_session, user, settings, NOW, send=True)

    assert report.new_offers == 2 and report.reminders == 0 and report.delivered_via == ""
    assert "Great &lt;fit&gt;" in report.html and "92%" in report.html
    path = Path(settings.report_dir) / f"2026-12-08-user{user.id}.html"
    assert path.read_text(encoding="utf-8") == report.html


class FakeSMTP:
    sent: ClassVar[list[EmailMessage]] = []
    calls: ClassVar[list[str]] = []

    def __init__(self, host: str, port: int, timeout: float) -> None:
        self.calls.append(f"connect {host}:{port}")

    def __enter__(self) -> "FakeSMTP":
        return self

    def __exit__(self, *exc: object) -> None:
        self.calls.append("quit")

    def starttls(self) -> None:
        self.calls.append("starttls")

    def login(self, user: str, password: str) -> None:
        self.calls.append(f"login {user}")

    def send_message(self, message: EmailMessage) -> None:
        self.sent.append(message)


def configure_channels(settings: Settings) -> None:
    settings.smtp_host, settings.smtp_port = "smtp.example", 587
    settings.smtp_user, settings.smtp_password = "bot", SecretStr("pw")
    settings.report_email_from, settings.report_email_to = "bot@example.com", "me@example.com"
    settings.telegram_bot_token, settings.telegram_chat_id = SecretStr("123:abc"), "42"


def telegram(requests: list[dict[str, Any]], status: int = 200) -> Channels:
    def handler(request: httpx.Request) -> httpx.Response:
        requests.append({"url": str(request.url), **json.loads(request.content)})
        body = {"ok": status == 200, "description": "Bad Request: chat not found"}
        return httpx.Response(status, json=body)

    return Channels(
        http_client=lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler)),
        smtp_class=FakeSMTP,  # type: ignore[arg-type]
    )


async def test_report_goes_out_by_email_and_telegram(
    db_session: AsyncSession, settings: Settings
) -> None:
    configure_channels(settings)
    FakeSMTP.sent, FakeSMTP.calls = [], []
    cv = await user_with_cv(db_session)
    await catalogue(db_session)
    user = await db_session.get(User, cv.user_id)
    assert user is not None
    requests: list[dict[str, Any]] = []

    report = await create_report(
        db_session, user, settings, NOW, send=True, channels=telegram(requests)
    )

    assert report.delivered_via == "email,telegram" and report.delivery_errors is None
    (message,) = FakeSMTP.sent
    assert message["To"] == "me@example.com" and "2 nowych ofert" in message["Subject"]
    assert FakeSMTP.calls == ["connect smtp.example:587", "starttls", "login bot", "quit"]
    html_part = message.get_body(("html",))
    assert html_part is not None and "Great &lt;fit&gt;" in html_part.get_content()
    (sent,) = requests
    assert sent["url"] == "https://api.telegram.org/bot123:abc/sendMessage"
    assert sent["chat_id"] == "42" and sent["parse_mode"] == "HTML"


async def test_a_failing_channel_does_not_stop_the_other(
    db_session: AsyncSession, settings: Settings
) -> None:
    configure_channels(settings)
    FakeSMTP.sent = []
    cv = await user_with_cv(db_session)
    await catalogue(db_session)
    user = await db_session.get(User, cv.user_id)
    assert user is not None

    report = await create_report(
        db_session, user, settings, NOW, send=True, channels=telegram([], status=400)
    )

    assert report.delivered_via == "email"
    assert report.delivery_errors == "telegram: Telegram HTTP 400 Bad Request: chat not found"
    assert "123:abc" not in (report.delivery_errors or "")  # the token never leaks into logs


async def test_empty_report_is_stored_but_not_sent(
    db_session: AsyncSession, settings: Settings
) -> None:
    configure_channels(settings)
    FakeSMTP.sent = []
    cv = await user_with_cv(db_session)
    user = await db_session.get(User, cv.user_id)
    assert user is not None
    requests: list[dict[str, Any]] = []

    report = await create_report(
        db_session, user, settings, NOW, send=True, channels=telegram(requests)
    )

    assert report.new_offers == report.reminders == 0
    assert report.delivered_via == "" and FakeSMTP.sent == [] and requests == []
    assert "Brak nowych ofert" in report.html


async def test_daily_run_once_per_registered_user_with_a_cv(
    db_session: AsyncSession, settings: Settings
) -> None:
    owner = await user_with_cv(db_session)
    guest = await user_with_cv(db_session, email="guest@example.com")
    guest_user = await db_session.get(User, guest.user_id)
    assert guest_user is not None
    guest_user.expires_at = NOW + timedelta(hours=10)
    db_session.add(User(email="nocv@example.com", full_name="No CV"))
    await catalogue(db_session)

    first = await run_daily_reports(db_session, settings, NOW)
    again = await run_daily_reports(db_session, settings, NOW + timedelta(hours=3))

    assert [r.user_id for r in first] == [owner.user_id] and again == []
    tomorrow = await run_daily_reports(db_session, settings, NOW + timedelta(days=1))
    # the window starts at the previous report: yesterday's offers are not repeated
    assert [r.new_offers for r in tomorrow] == [0]


def test_worker_runs_the_report_daily() -> None:
    job = next(j for j in worker.WorkerSettings.cron_jobs if j.name == "cron:daily_report")
    assert job.hour == {6} and job.minute == {0} and job.unique


# --- pages ---


async def test_reports_page_threshold_and_generate(
    client: AsyncClient, db_session: AsyncSession, settings: Settings
) -> None:
    cv = await user_with_cv(db_session)
    login_as(client, cv.user_id)

    page = (await client.get("/app/reports")).text
    assert 'value="70"' in page and "brak danych SMTP" in page
    assert "Nie ma jeszcze raportów" in page

    assert (
        await client.post("/app/reports/settings", data={"threshold": "101"})
    ).status_code == 422
    saved = await client.post("/app/reports/settings", data={"threshold": "85"})
    assert saved.status_code == 303 and 'value="85"' in (await client.get("/app/reports")).text

    generated = await client.post("/app/reports/generate")
    assert generated.status_code == 303
    report = await client.get(generated.headers["location"])
    assert report.status_code == 200 and "co najmniej 85%" in report.text
    listing = (await client.get("/app/reports")).text
    assert "Nie ma jeszcze raportów" not in listing and "<td>0</td>" in listing


async def test_other_users_reports_are_not_found(
    client: AsyncClient, db_session: AsyncSession, settings: Settings
) -> None:
    cv = await user_with_cv(db_session)
    user = await db_session.get(User, cv.user_id)
    assert user is not None
    report = await create_report(db_session, user, settings, NOW, send=False)
    other = await user_with_cv(db_session, email="other@example.com")
    login_as(client, other.user_id)
    assert (await client.get(f"/app/reports/{report.id}")).status_code == 404
    assert (await db_session.scalars(select(DailyReport))).all() == [report]
