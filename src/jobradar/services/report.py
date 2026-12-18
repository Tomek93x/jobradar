"""Daily report: new offers matching the user's CVs above a threshold + tracker reminders.

Delivered by e-mail (SMTP) and Telegram when configured in .env; always stored in the
database (shown on /app/reports) and written as an HTML file to JOBRADAR_REPORT_DIR.
"""

import asyncio
import html
import logging
import smtplib
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from email.message import EmailMessage
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from jobradar.config import Settings
from jobradar.matching_scale import match_percent
from jobradar.models import CV, Application, DailyReport, JobOffer, User
from jobradar.services.tracker import follow_up_since, follow_ups_due
from jobradar.visibility import sees_private_offers, visible_offers

logger = logging.getLogger(__name__)

WARSAW = ZoneInfo("Europe/Warsaw")
FIRST_REPORT_WINDOW = timedelta(hours=24)
MAX_WINDOW = timedelta(days=7)  # after a long pause, do not dump weeks of offers at once
MAX_OFFERS = 30
TELEGRAM_API = "https://api.telegram.org"


@dataclass(frozen=True)
class ReportOffer:
    offer: JobOffer
    percent: int
    cv_title: str


@dataclass
class ReportContent:
    user: User
    report_date: date
    threshold: int
    since: datetime
    offers: list[ReportOffer] = field(default_factory=list)
    reminders: list[Application] = field(default_factory=list)

    @property
    def is_empty(self) -> bool:
        return not self.offers and not self.reminders


def threshold_for(user: User, settings: Settings) -> int:
    value = (
        user.report_min_match if user.report_min_match is not None else settings.report_min_match
    )
    return min(max(value, 0), 100)


async def new_matching_offers(
    session: AsyncSession,
    user_id: int,
    since: datetime,
    threshold: int,
    settings: Settings,
    *,
    private: bool,
) -> list[ReportOffer]:
    """Active offers added after `since` that match any of the user's CVs at >= threshold%.

    One query over all the user's CVs; each offer appears once, with its best CV.
    """
    low, high = settings.similarity_scale_low, settings.similarity_scale_high
    # percent rounds, so >= threshold means scaled >= threshold - 0.5
    floor = low + (high - low) * max(threshold - 0.5, 0) / 100
    similarity = (1 - JobOffer.embedding.cosine_distance(CV.embedding)).label("similarity")
    rows = await session.execute(
        select(JobOffer, CV.title, similarity)
        .join(CV, CV.user_id == user_id)
        .options(joinedload(JobOffer.company), joinedload(JobOffer.links))
        .where(
            CV.embedding.is_not(None),
            JobOffer.embedding.is_not(None),
            JobOffer.expired_at.is_(None),
            JobOffer.created_at > since,
            similarity >= floor,
            visible_offers(private),
        )
        .order_by(similarity.desc(), JobOffer.id)
    )
    best: dict[int, ReportOffer] = {}
    for offer, cv_title, sim in rows.unique():
        if offer.id not in best:
            best[offer.id] = ReportOffer(offer, match_percent(float(sim), low, high), cv_title)
    return [o for o in best.values() if o.percent >= threshold][:MAX_OFFERS]


async def _since(session: AsyncSession, user_id: int, now: datetime) -> datetime:
    last = await session.scalar(
        select(func.max(DailyReport.created_at)).where(DailyReport.user_id == user_id)
    )
    since = last or now - FIRST_REPORT_WINDOW
    return max(since, now - MAX_WINDOW)


async def build_report(
    session: AsyncSession, user: User, settings: Settings, now: datetime
) -> ReportContent:
    threshold = threshold_for(user, settings)
    since = await _since(session, user.id, now)
    return ReportContent(
        user=user,
        report_date=now.astimezone(WARSAW).date(),
        threshold=threshold,
        since=since,
        offers=await new_matching_offers(
            session,
            user.id,
            since,
            threshold,
            settings,
            private=sees_private_offers(user, settings),
        ),
        reminders=await follow_ups_due(session, now, user_id=user.id),
    )


def render_html(content: ReportContent, settings: Settings, now: datetime) -> str:
    from jobradar.web.templating import templates  # web layer imports services, not vice versa

    template = templates.get_template("report_email.html")
    return template.render(
        report=content,
        base_url=settings.public_base_url.rstrip("/"),
        days_waiting=lambda a: (now - follow_up_since(a)).days,
    )


def subject_line(content: ReportContent) -> str:
    return (
        f"JobRadar {content.report_date:%d.%m}: {len(content.offers)} nowych ofert, "
        f"{len(content.reminders)} przypomnień"
    )


def telegram_text(content: ReportContent, settings: Settings) -> str:
    """Short HTML message (Telegram's subset); the full report is on the page."""
    base = settings.public_base_url.rstrip("/")
    lines = [f"<b>{html.escape(subject_line(content))}</b>"]
    for item in content.offers[:10]:
        offer = item.offer
        link = offer.links[0].url if offer.links else f"{base}/app/offers"
        lines.append(
            f'• {item.percent}% <a href="{html.escape(link)}">{html.escape(offer.title)}</a>'
            f" · {html.escape(offer.company.name)}"
        )
    if len(content.offers) > 10:
        lines.append(f"… i {len(content.offers) - 10} więcej")
    if content.reminders:
        lines.append("")
        lines.append("<b>Czas na follow-up:</b>")
        lines += [f"• {html.escape(a.offer.title)} · {html.escape(a.offer.company.name)}"
                  for a in content.reminders]  # fmt: skip
    lines.append(f'\n<a href="{base}/app/reports">Pełny raport</a>')
    return "\n".join(lines)


# --- channels ---


def email_configured(settings: Settings) -> bool:
    return bool(settings.smtp_host and settings.report_email_from and settings.report_email_to)


def telegram_configured(settings: Settings) -> bool:
    return bool(settings.telegram_bot_token and settings.telegram_chat_id)


def _send_email_blocking(
    settings: Settings, subject: str, html_body: str, text: str, smtp_class: type[smtplib.SMTP]
) -> None:
    assert settings.smtp_host and settings.report_email_from and settings.report_email_to
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = settings.report_email_from
    message["To"] = settings.report_email_to
    message.set_content(text)
    message.add_alternative(html_body, subtype="html")
    with smtp_class(settings.smtp_host, settings.smtp_port, timeout=30) as smtp:
        if settings.smtp_starttls:
            smtp.starttls()
        if settings.smtp_user and settings.smtp_password:
            smtp.login(settings.smtp_user, settings.smtp_password.get_secret_value())
        smtp.send_message(message)


async def send_email(
    settings: Settings,
    subject: str,
    html_body: str,
    text: str,
    smtp_class: type[smtplib.SMTP] = smtplib.SMTP,
) -> None:
    await asyncio.to_thread(_send_email_blocking, settings, subject, html_body, text, smtp_class)


async def send_telegram(settings: Settings, text: str, client: httpx.AsyncClient) -> None:
    assert settings.telegram_bot_token and settings.telegram_chat_id
    token = settings.telegram_bot_token.get_secret_value()
    response = await client.post(
        f"{TELEGRAM_API}/bot{token}/sendMessage",
        json={"chat_id": settings.telegram_chat_id, "text": text, "parse_mode": "HTML",
              "link_preview_options": {"is_disabled": True}},
    )  # fmt: skip
    if response.status_code != 200:
        # The URL holds the token: report only the status and Telegram's description.
        detail = response.json().get("description", "") if response.content else ""
        raise RuntimeError(f"Telegram HTTP {response.status_code} {detail}".strip())


@dataclass
class Channels:
    """Delivery dependencies, replaceable in tests."""

    http_client: Callable[[], httpx.AsyncClient] = lambda: httpx.AsyncClient(timeout=20)
    smtp_class: type[smtplib.SMTP] = smtplib.SMTP


async def deliver(
    content: ReportContent, html_body: str, settings: Settings, channels: Channels
) -> tuple[list[str], list[str]]:
    """Send on every configured channel; one failing channel does not stop the other."""
    sent: list[str] = []
    errors: list[str] = []
    text = telegram_text(content, settings)
    if email_configured(settings):
        try:
            plain = html.unescape(text.replace("<b>", "").replace("</b>", ""))
            await send_email(
                settings, subject_line(content), html_body, plain, smtp_class=channels.smtp_class
            )
            sent.append("email")
        except (OSError, smtplib.SMTPException) as exc:
            errors.append(f"email: {exc}")
    if telegram_configured(settings):
        try:
            async with channels.http_client() as client:
                await send_telegram(settings, text, client)
            sent.append("telegram")
        except (httpx.HTTPError, RuntimeError, ValueError) as exc:
            errors.append(f"telegram: {exc}")
    for error in errors:
        logger.warning("Daily report for user %s not delivered: %s", content.user.id, error)
    return sent, errors


def write_file(report_dir: str, content: ReportContent, html_body: str) -> Path | None:
    path = Path(report_dir) / f"{content.report_date.isoformat()}-user{content.user.id}.html"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(html_body, encoding="utf-8")
    except OSError as exc:
        logger.warning("Report file %s not written: %s", path, exc)
        return None
    return path


async def create_report(
    session: AsyncSession,
    user: User,
    settings: Settings,
    now: datetime,
    *,
    send: bool,
    channels: Channels | None = None,
) -> DailyReport:
    """Build, store (replacing today's) and optionally send one user's report."""
    built = await build_report(session, user, settings, now)
    html_body = render_html(built, settings, now)
    sent: list[str] = []
    errors: list[str] = []
    if send and not built.is_empty:
        sent, errors = await deliver(built, html_body, settings, channels or Channels())
    write_file(settings.report_dir, built, html_body)
    await session.execute(
        delete(DailyReport).where(
            DailyReport.user_id == user.id, DailyReport.report_date == built.report_date
        )
    )
    report = DailyReport(
        user_id=user.id,
        report_date=built.report_date,
        created_at=now,
        threshold=built.threshold,
        new_offers=len(built.offers),
        reminders=len(built.reminders),
        delivered_via=",".join(sent),
        delivery_errors="\n".join(errors) or None,
        html=html_body,
    )
    session.add(report)
    await session.commit()
    return report


async def run_daily_reports(
    session: AsyncSession, settings: Settings, now: datetime, channels: Channels | None = None
) -> list[DailyReport]:
    """The daily job: one report per registered (non-guest) user with a CV, once a day."""
    today = now.astimezone(WARSAW).date()
    done = select(DailyReport.user_id).where(DailyReport.report_date == today)
    users = (
        await session.scalars(
            select(User)
            .where(
                User.expires_at.is_(None),
                User.id.in_(select(CV.user_id)),
                User.id.not_in(done),
            )
            .order_by(User.id)
        )
    ).all()
    reports = []
    for user in users:
        reports.append(
            await create_report(session, user, settings, now, send=True, channels=channels)
        )
    return reports
