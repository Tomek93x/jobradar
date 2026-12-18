"""Session-based login (demo, guest and owner accounts, no passwords) and authorization."""

import secrets
from datetime import UTC, datetime
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from jobradar.config import Settings, get_settings
from jobradar.db.session import get_session
from jobradar.models import CV, User

SESSION_USER_KEY = "user_id"
OWNER_EMAIL = "owner@jobradar.invalid"


def log_in(request: Request, user: User) -> None:
    request.session.clear()  # new session on login: no fixation of a previous one
    request.session[SESSION_USER_KEY] = user.id


def log_out(request: Request) -> None:
    request.session.clear()


async def first_demo_user(session: AsyncSession) -> User | None:
    query = select(User).where(User.is_demo.is_(True)).order_by(User.id).limit(1)
    return (await session.execute(query)).scalar_one_or_none()


async def owner_account(session: AsyncSession) -> User:
    """The owner's account, created on the first owner login. Commits when created."""
    owner = await session.scalar(select(User).where(User.is_owner.is_(True)).limit(1))
    if owner is None:
        owner = User(email=OWNER_EMAIL, full_name="Właściciel", is_owner=True)
        session.add(owner)
        await session.commit()
    return owner


def is_admin_token(token: str, settings: Settings) -> bool:
    """Constant-time check against JOBRADAR_ADMIN_API_TOKEN; False if no token is set."""
    expected = settings.admin_api_token
    return expected is not None and secrets.compare_digest(
        token.encode(), expected.get_secret_value().encode()
    )


async def get_optional_user(
    request: Request, session: Annotated[AsyncSession, Depends(get_session)]
) -> User | None:
    user_id = request.session.get(SESSION_USER_KEY)
    if not isinstance(user_id, int):
        return None
    user = await session.get(User, user_id)
    if user is not None and user.expires_at is not None and user.expires_at <= datetime.now(UTC):
        user = None  # expired guest, about to be purged
    if user is None:  # user deleted since login
        log_out(request)
    return user


async def require_user(
    user: Annotated[User | None, Depends(get_optional_user)],
) -> User:
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="Login required")
    return user


async def get_owned_cv(session: AsyncSession, user: User, cv_id: int) -> CV:
    """The CV if it belongs to `user`; 404 otherwise (does not reveal other users' CVs)."""
    cv = await session.get(CV, cv_id)
    if cv is None or cv.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="CV not found")
    return cv


_bearer = HTTPBearer(auto_error=False)


async def require_admin(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> None:
    """Write access to shared data (offers). The demo session never grants it."""
    if credentials is None:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            detail="Admin token required",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if not is_admin_token(credentials.credentials, settings):
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="Invalid admin token")


def client_ip(request: Request) -> str:
    """Client address as seen by the app. Behind a reverse proxy, run uvicorn with
    --proxy-headers and --forwarded-allow-ips so this is the real client, not the proxy."""
    return request.client.host if request.client else "unknown"
