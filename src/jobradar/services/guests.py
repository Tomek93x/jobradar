"""Guest accounts: anonymous visitors who try JobRadar with their own CV.

A guest is a regular `User` with `expires_at` set. The session logs in as that user, so CV
ownership checks, matching and AI assessments work exactly as for the demo account. All guest
data (user, CV, match results) is deleted when it expires or when the guest asks for it.
"""

import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from jobradar.config import Settings
from jobradar.cv_input import cv_title
from jobradar.models import CV, MatchResult, User
from jobradar.services.assessment import QuotaSubject, reserve_quota

GUEST_EMAIL_DOMAIN = "guest.jobradar.invalid"
GUEST_NAME = "Gość"


def upload_quota_subject(client_ip: str, settings: Settings) -> QuotaSubject:
    return QuotaSubject(f"cv-upload:ip:{client_ip}", None, settings.guest_cv_daily_limit_per_ip)


async def save_guest_cv(
    session: AsyncSession,
    current: User | None,
    text: str,
    *,
    client_ip: str,
    settings: Settings,
) -> CV:
    """Store an uploaded CV for a guest and return it (its embedding is still to be computed).

    A visitor who already is a guest gets their CV replaced; anyone else (anonymous or demo)
    gets a new guest account. Each upload counts against the per-IP upload limit
    (raises QuotaExceededError). Commits.
    """
    await reserve_quota(
        session, upload_quota_subject(client_ip, settings), settings.gemini_embedding_model, 1
    )
    expires_at = datetime.now(UTC) + timedelta(hours=settings.guest_cv_ttl_hours)
    title = cv_title(text)

    if current is not None and current.is_guest:
        existing = await session.scalar(
            select(CV).where(CV.user_id == current.id).order_by(CV.id).limit(1)
        )
        if existing is not None:
            # Assessments of the old text describe the old CV: drop them with it.
            await session.execute(delete(MatchResult).where(MatchResult.cv_id == existing.id))
            existing.title, existing.content, existing.embedding = title, text, None
            current.expires_at = expires_at
            await session.commit()
            return existing

    user = User(
        email=f"{secrets.token_hex(12)}@{GUEST_EMAIL_DOMAIN}",
        full_name=GUEST_NAME,
        expires_at=expires_at,
    )
    cv = CV(user=user, title=title, content=text)
    session.add(cv)
    await session.commit()
    return cv
