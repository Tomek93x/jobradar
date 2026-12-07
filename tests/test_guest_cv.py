"""Own CV: paste or PDF upload creates a guest account bound to the session."""

from datetime import UTC, datetime, timedelta

from httpx import AsyncClient, Response
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from jobradar.config import Settings
from jobradar.embeddings import FakeEmbeddingProvider
from jobradar.embeddings.indexing import embed_pending_cvs, embed_pending_offers
from jobradar.models import CV, LlmUsage, MatchResult, User
from jobradar.queue import EMBED_CVS
from tests.conftest import FakeJobQueue, login_as
from tests.factories import make_company, make_offer, make_user_with_cv
from tests.pdf_factory import make_pdf

CV_TEXT = (
    "Piotr Nowak, Python Developer\n"
    "3 lata komercyjnego doświadczenia: FastAPI, Django, PostgreSQL, Redis, Docker.\n"
    "Projektowałem REST API dla e-commerce i zadania w tle w Celery.\n"
    "Testy w pytest, CI/CD w GitHub Actions, podstawy Kubernetes.\n"
    "Szukam pracy zdalnej, angielski B2."
)
PDF_LINES = [
    "Ewa Lis - Data Engineer",
    "Python, Airflow, Spark and PostgreSQL for 4 years in fintech.",
    "Built batch and streaming pipelines, dbt models and data quality checks.",
    "Cloud: AWS (S3, Glue, Redshift), Terraform, Docker.",
    "Looking for a remote or hybrid role in Warsaw.",
]


async def upload(client: AsyncClient, text: str = CV_TEXT, **extra: str) -> Response:
    data = {"text": text, "consent": "true", **extra}
    return await client.post("/cv", data=data)


async def upload_pdf(client: AsyncClient, pdf: bytes) -> Response:
    return await client.post(
        "/cv",
        data={"consent": "true"},
        files={"file": ("cv.pdf", pdf, "application/pdf")},
    )


def cv_id_from(response: Response) -> int:
    assert response.status_code == 303, response.text
    return int(response.headers["location"].rstrip("/").rsplit("/", 1)[1])


async def count(session: AsyncSession, model: type) -> int:
    return (await session.execute(select(func.count()).select_from(model))).scalar_one()


# --- form ---


async def test_form_shows_limits_and_privacy_notice(client: AsyncClient) -> None:
    html = (await client.get("/cv/new")).text
    assert 'enctype="multipart/form-data"' in html
    assert "Google Gemini" in html and "24 godzin" in html
    assert "Do 2 MB i 10 stron" in html


async def test_landing_links_to_own_cv(client: AsyncClient) -> None:
    assert "Sprawdź własne CV" in (await client.get("/")).text


# --- creating a guest ---


async def test_pasted_cv_creates_guest_logged_in_by_session(
    client: AsyncClient, db_session: AsyncSession, job_queue: FakeJobQueue
) -> None:
    response = await upload(client, "  " + CV_TEXT + "\r\n\r\n\r\n")

    cv_id = cv_id_from(response)
    cv = await db_session.get(CV, cv_id)
    assert cv is not None and cv.content == CV_TEXT and cv.embedding is None
    assert cv.title == "Piotr Nowak, Python Developer"
    user = await db_session.get(User, cv.user_id)
    assert user is not None and user.is_guest and not user.is_demo
    assert user.expires_at is not None
    assert timedelta(hours=23) < user.expires_at - datetime.now(UTC) <= timedelta(hours=24)
    assert job_queue.jobs == [(EMBED_CVS, ([cv_id],))]

    page = await client.get(f"/app/cvs/{cv_id}")  # the session now owns this CV
    assert page.status_code == 200
    assert "Analizujemy Twoje CV" in page.text and "bez konta" in page.text


async def test_pdf_upload_extracts_text(client: AsyncClient, db_session: AsyncSession) -> None:
    cv_id = cv_id_from(await upload_pdf(client, make_pdf(PDF_LINES)))

    cv = await db_session.get(CV, cv_id)
    assert cv is not None
    assert cv.title == "Ewa Lis - Data Engineer"
    assert "Airflow, Spark and PostgreSQL" in cv.content


async def test_invalid_input_is_rejected_without_creating_anything(
    client: AsyncClient, db_session: AsyncSession, job_queue: FakeJobQueue
) -> None:
    users_before = await count(db_session, User)

    no_consent = await client.post("/cv", data={"text": CV_TEXT})
    too_short = await upload(client, "Python developer")
    empty = await upload(client, "   ")
    scan = await upload_pdf(client, make_pdf([]))
    not_pdf = await upload_pdf(client, b"just text, renamed to .pdf" * 20)

    assert no_consent.status_code == 422 and "zgodę" in no_consent.text
    assert CV_TEXT.split("\n")[0] in no_consent.text  # the pasted text is kept in the form
    assert too_short.status_code == 422 and "za krótkie" in too_short.text
    assert empty.status_code == 422 and "Wklej tekst CV albo wybierz plik PDF" in empty.text
    assert scan.status_code == 422 and "warstwy tekstowej" in scan.text
    assert not_pdf.status_code == 422 and "To nie jest plik PDF" in not_pdf.text
    assert await count(db_session, User) == users_before
    assert await count(db_session, LlmUsage) == 0  # invalid uploads do not use the limit
    assert job_queue.jobs == []


async def test_guest_reupload_replaces_cv_and_drops_its_assessments(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    cv_id = cv_id_from(await upload(client))
    offer = await make_offer(db_session, await make_company(db_session))
    db_session.add(MatchResult(cv_id=cv_id, offer_id=offer.id, similarity=0.8, llm_score=70))
    await db_session.flush()

    again = cv_id_from(await upload(client, CV_TEXT.replace("3 lata", "5 lat")))

    assert again == cv_id
    cv = await db_session.get(CV, cv_id)
    await db_session.refresh(cv)
    assert cv is not None and "5 lat" in cv.content
    assert await count(db_session, MatchResult) == 0
    assert await count(db_session, User) == 1


async def test_demo_user_uploading_becomes_a_separate_guest(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    demo_cv = await make_user_with_cv(db_session)
    demo_cv_id, demo_content = demo_cv.id, demo_cv.content
    login_as(client, demo_cv.user_id)

    guest_cv_id = cv_id_from(await upload(client))

    assert guest_cv_id != demo_cv_id
    demo_after = await db_session.get(CV, demo_cv_id)
    assert demo_after is not None and demo_after.content == demo_content  # demo untouched
    # The session switched to the guest: the demo CV is not theirs.
    assert (await client.get(f"/app/cvs/{demo_cv_id}")).status_code == 404


async def test_uploads_are_limited_per_ip(
    client: AsyncClient, db_session: AsyncSession, app_settings: Settings
) -> None:
    app_settings.guest_cv_daily_limit_per_ip = 2
    cv_id_from(await upload(client))
    cv_id_from(await upload(client))

    third = await upload(client)

    assert third.status_code == 429
    assert "wgrano już 2 CV" in third.text
    usage = (await db_session.execute(select(LlmUsage.quota_key))).scalars().all()
    assert usage == ["cv-upload:ip:127.0.0.1"] * 2


# --- the guest uses the app like the demo ---


async def test_guest_gets_matches_and_ai_assessment_charged_per_ip(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    offer = await make_offer(
        db_session, await make_company(db_session), description="Python, FastAPI, Kubernetes."
    )
    offer_id = offer.id
    cv_id = cv_id_from(await upload(client))
    provider = FakeEmbeddingProvider()
    await embed_pending_offers(db_session, provider)
    await embed_pending_cvs(db_session, provider)  # what the worker does after the upload

    page = await client.get(f"/app/cvs/{cv_id}")
    started = await client.post(f"/app/cvs/{cv_id}/offers/{offer_id}/assessment")

    assert f"/app/cvs/{cv_id}/offers/{offer_id}" in page.text
    assert 'aria-busy="true"' in started.text
    keys = sorted((await db_session.execute(select(LlmUsage.quota_key))).scalars())
    assert keys == ["cv-upload:ip:127.0.0.1", "ip:127.0.0.1"]


async def test_expired_guest_session_is_logged_out(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    cv_id = cv_id_from(await upload(client))
    cv = await db_session.get(CV, cv_id)
    assert cv is not None
    user = await db_session.get(User, cv.user_id)
    assert user is not None
    user.expires_at = datetime.now(UTC) - timedelta(minutes=1)
    await db_session.flush()

    response = await client.get(f"/app/cvs/{cv_id}")

    assert response.status_code == 303
    assert response.headers["location"].endswith("/")
