from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from jobradar.auth import client_ip, get_owned_cv, require_user
from jobradar.config import Settings, get_settings
from jobradar.db.session import get_session
from jobradar.llm import LLMError, MatchScorer
from jobradar.models import User
from jobradar.queue import EMBED_CVS, JobQueue, get_job_queue
from jobradar.repositories.matching import CvEmbeddingState, cv_embedding_state, top_offers_for_cv
from jobradar.schemas.assessment import (
    AssessedMatches,
    AssessedMatchRead,
    AssessmentRead,
    QuotaRead,
)
from jobradar.schemas.match import CvMatches, OfferMatch
from jobradar.schemas.offer import OfferRead
from jobradar.services.assessment import (
    AssessedMatch,
    QuotaExceededError,
    assess_top_matches,
    quota_subject_for,
)
from jobradar.visibility import sees_private_offers

router = APIRouter(prefix="/cvs", tags=["matching"])

SessionDep = Annotated[AsyncSession, Depends(get_session)]
QueueDep = Annotated[JobQueue, Depends(get_job_queue)]
UserDep = Annotated[User, Depends(require_user)]


@router.get(
    "/{cv_id}/matches",
    response_model=CvMatches,
    responses={
        401: {"description": "Not logged in"},
        404: {"description": "No such CV owned by the current user"},
        409: {"description": "CV embedding is not computed yet"},
    },
)
async def match_offers(
    cv_id: int,
    session: SessionDep,
    queue: QueueDep,
    user: UserDep,
    settings: Annotated[Settings, Depends(get_settings)],
    limit: Annotated[int, Query(ge=1, le=50)] = 10,
) -> CvMatches:
    """Top `limit` offers most similar to the CV (cosine similarity of embeddings).

    Only for the logged-in owner of the CV.
    """
    await get_owned_cv(session, user, cv_id)
    state = await cv_embedding_state(session, cv_id)
    if state is CvEmbeddingState.PENDING:
        # Make sure the vector is on its way (the job is a no-op if it already exists).
        await queue.enqueue(EMBED_CVS, [cv_id])
        raise HTTPException(
            status.HTTP_409_CONFLICT, detail="CV embedding is not ready yet, try again shortly"
        )

    matches = await top_offers_for_cv(
        session, cv_id, limit, private=sees_private_offers(user, settings)
    )
    return CvMatches(
        cv_id=cv_id,
        items=[
            OfferMatch(offer=OfferRead.model_validate(offer), similarity=similarity)
            for offer, similarity in matches
        ],
    )


def get_match_scorer(request: Request) -> MatchScorer:
    """FastAPI dependency; the scorer is created in the app lifespan."""
    scorer: MatchScorer = request.app.state.match_scorer
    return scorer


@router.post(
    "/{cv_id}/matches/assessments",
    response_model=AssessedMatches,
    responses={
        401: {"description": "Not logged in"},
        404: {"description": "No such CV owned by the current user"},
        409: {"description": "CV embedding is not computed yet"},
        429: {"description": "Daily LLM quota exceeded (per user, or per IP for demo)"},
        503: {"description": "LLM provider unavailable"},
    },
)
async def assess_matches(
    request: Request,
    cv_id: int,
    session: SessionDep,
    queue: QueueDep,
    user: UserDep,
    scorer: Annotated[MatchScorer, Depends(get_match_scorer)],
    settings: Annotated[Settings, Depends(get_settings)],
    limit: Annotated[int, Query(ge=1, le=10)] = 5,
) -> AssessedMatches:
    """LLM assessment (score 0-100, strengths, gaps, rationale) of the CV's top `limit` matches.

    Results are cached per (CV, offer) and recomputed only when either text, the model or the
    prompt changes. Only new LLM calls count against the 24 h quota.
    """
    cv = await get_owned_cv(session, user, cv_id)
    state = await cv_embedding_state(session, cv_id)
    if state is CvEmbeddingState.MISSING_CV:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="CV not found")
    if state is CvEmbeddingState.PENDING:
        await queue.enqueue(EMBED_CVS, [cv_id])
        raise HTTPException(
            status.HTTP_409_CONFLICT, detail="CV embedding is not ready yet, try again shortly"
        )
    try:
        matches, quota = await assess_top_matches(
            session,
            scorer,
            cv,
            limit=limit,
            subject=quota_subject_for(user, client_ip(request), settings),
            max_concurrency=settings.llm_max_concurrency,
            private=sees_private_offers(user, settings),
        )
    except QuotaExceededError as exc:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            detail={
                "message": "Daily LLM assessment limit reached",
                "limit": exc.quota.limit,
                "used": exc.quota.used,
                "remaining": exc.quota.remaining,
                "needed": exc.needed,
            },
        ) from exc
    except LLMError as exc:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, detail="LLM provider unavailable, try again later"
        ) from exc

    return AssessedMatches(
        cv_id=cv_id,
        items=[_assessed_read(m) for m in matches],
        quota=QuotaRead(limit=quota.limit, used=quota.used, remaining=quota.remaining),
    )


def _assessed_read(item: AssessedMatch) -> AssessedMatchRead:
    assessment = None
    match = item.match
    if match is not None:
        assert match.llm_score is not None and match.scored_at is not None
        assessment = AssessmentRead(
            score=match.llm_score,
            strengths=match.llm_strengths or [],
            gaps=match.llm_gaps or [],
            rationale=match.llm_rationale or "",
            model=match.llm_model or "",
            scored_at=match.scored_at,
            cached=item.cached,
        )
    return AssessedMatchRead(
        offer=OfferRead.model_validate(item.offer),
        similarity=item.similarity,
        assessment=assessment,
    )
