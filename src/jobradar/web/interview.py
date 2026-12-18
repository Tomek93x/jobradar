"""Interview preparation on the offer page (HTMX): start, poll, show."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse

from jobradar.auth import client_ip
from jobradar.llm.interview import QuestionGenerator, get_question_generator
from jobradar.queue import PREPARE_INTERVIEW
from jobradar.services.assessment import (
    QuotaExceededError,
    quota_subject_for,
    release_reservation,
    reserve_quota,
)
from jobradar.services.interview import current_prep, prep_input_hash, prep_job_id
from jobradar.web.routes import (
    MAX_POLLS,
    OptionalUserDep,
    QueueDep,
    SessionDep,
    SettingsDep,
    fragment,
    load_pair,
    page_user,
)

router = APIRouter(include_in_schema=False)


GeneratorDep = Annotated[QuestionGenerator, Depends(get_question_generator)]


@router.post(
    "/app/cvs/{cv_id}/offers/{offer_id}/interview",
    name="start_interview_prep",
    response_class=HTMLResponse,
)
async def start(
    request: Request,
    cv_id: int,
    offer_id: int,
    user: OptionalUserDep,
    session: SessionDep,
    settings: SettingsDep,
    generator: GeneratorDep,
    queue: QueueDep,
) -> HTMLResponse:
    current = page_user(user)
    cv, offer = await load_pair(session, current, cv_id, offer_id, settings)
    ids = {"cv_id": cv.id, "offer_id": offer.id}
    cached = await current_prep(session, generator.model, cv, offer)
    if cached is not None:
        return fragment(request, "_interview.html", prep=cached)

    subject = quota_subject_for(current, client_ip(request), settings)
    try:
        (reservation,) = await reserve_quota(session, subject, generator.model, 1)
    except QuotaExceededError as exc:
        return fragment(request, "_assessment_limit.html", quota=exc.quota)

    job_id = prep_job_id(cv.id, offer.id, prep_input_hash(generator.model, cv, offer))
    result = await queue.enqueue(PREPARE_INTERVIEW, cv.id, offer.id, reservation.id, job_id=job_id)
    if result != "enqueued":
        await release_reservation(session, reservation.id)  # duplicate click or queue down
    if result == "failed":
        message = "Kolejka zadań jest chwilowo niedostępna. Spróbuj ponownie za chwilę."
        return fragment(request, "_interview_error.html", message=message, **ids)
    return fragment(request, "_interview_pending.html", job_id=job_id, poll=1, **ids)


@router.get(
    "/app/cvs/{cv_id}/offers/{offer_id}/interview",
    name="poll_interview_prep",
    response_class=HTMLResponse,
)
async def poll(
    request: Request,
    cv_id: int,
    offer_id: int,
    job: str,
    user: OptionalUserDep,
    session: SessionDep,
    settings: SettingsDep,
    generator: GeneratorDep,
    queue: QueueDep,
    poll: int = 1,
) -> HTMLResponse:
    current = page_user(user)
    cv, offer = await load_pair(session, current, cv_id, offer_id, settings)
    ids = {"cv_id": cv.id, "offer_id": offer.id}
    done = await current_prep(session, generator.model, cv, offer)
    if done is not None:
        return fragment(request, "_interview.html", prep=done)
    state = await queue.job_state(job)
    if state == "pending" and poll < MAX_POLLS:
        return fragment(request, "_interview_pending.html", job_id=job, poll=poll + 1, **ids)
    message = (
        "Generowanie trwa dłużej niż zwykle. Spróbuj ponownie za chwilę."
        if state == "pending"
        else "Nie udało się przygotować pytań (usługa modelu może być przeciążona). "
        "Nie wliczyliśmy tej próby do limitu."
    )
    return fragment(request, "_interview_error.html", message=message, **ids)
