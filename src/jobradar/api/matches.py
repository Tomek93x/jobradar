from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from jobradar.db.session import get_session
from jobradar.queue import EMBED_CVS, JobQueue, get_job_queue
from jobradar.repositories.matching import CvEmbeddingState, cv_embedding_state, top_offers_for_cv
from jobradar.schemas.match import CvMatches, OfferMatch
from jobradar.schemas.offer import OfferRead

router = APIRouter(prefix="/cvs", tags=["matching"])

SessionDep = Annotated[AsyncSession, Depends(get_session)]
QueueDep = Annotated[JobQueue, Depends(get_job_queue)]


@router.get(
    "/{cv_id}/matches",
    response_model=CvMatches,
    responses={409: {"description": "CV embedding is not computed yet"}},
)
async def match_offers(
    cv_id: int,
    session: SessionDep,
    queue: QueueDep,
    limit: Annotated[int, Query(ge=1, le=50)] = 10,
) -> CvMatches:
    """Top `limit` offers most similar to the CV (cosine similarity of embeddings)."""
    state = await cv_embedding_state(session, cv_id)
    if state is CvEmbeddingState.MISSING_CV:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="CV not found")
    if state is CvEmbeddingState.PENDING:
        # Make sure the vector is on its way (the job is a no-op if it already exists).
        await queue.enqueue(EMBED_CVS, [cv_id])
        raise HTTPException(
            status.HTTP_409_CONFLICT, detail="CV embedding is not ready yet, try again shortly"
        )

    matches = await top_offers_for_cv(session, cv_id, limit)
    return CvMatches(
        cv_id=cv_id,
        items=[
            OfferMatch(offer=OfferRead.model_validate(offer), similarity=similarity)
            for offer, similarity in matches
        ],
    )
