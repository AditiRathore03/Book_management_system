from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import settings
from ..db import get_session
from ..errors import EmailTakenError, InvalidCredentialsError, RefreshReusedError, TokenInvalidError
from ..models import RefreshToken, User
from ..schemas import LoginRequest, RefreshRequest, RegisterRequest, TokenPairResponse, UserPublic
from ..security import create_access_token, hash_password, hash_refresh_token, new_refresh_token, verify_password

router = APIRouter(prefix="/auth", tags=["auth"])


async def _issue_token_pair(session: AsyncSession, user: User) -> TokenPairResponse:
    access_token, access_expires_at = create_access_token(user.id)
    raw_refresh, refresh_hash = new_refresh_token()
    refresh_expires_at = datetime.now(timezone.utc) + timedelta(days=settings.refresh_token_expire_days)

    session.add(RefreshToken(user_id=user.id, token_hash=refresh_hash, expires_at=refresh_expires_at))
    await session.commit()

    expires_in = int((access_expires_at - datetime.now(timezone.utc)).total_seconds())
    return TokenPairResponse(
        access_token=access_token,
        refresh_token=raw_refresh,
        expires_in=expires_in,
        user=UserPublic.model_validate(user),
    )


async def _revoke_all_refresh_tokens(session: AsyncSession, user_id: int) -> None:
    """Reuse of a consumed refresh token means the token (or an ancestor of it) was stolen.

    We can't tell which device is the attacker, so the safe response is to kill every live
    session for the user rather than just the one chain — forcing a fresh login everywhere.
    """
    result = await session.execute(
        select(RefreshToken).where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
    )
    now = datetime.now(timezone.utc)
    for token_row in result.scalars():
        token_row.revoked_at = now
    await session.commit()


@router.post("/register", response_model=TokenPairResponse, status_code=201)
async def register(payload: RegisterRequest, session: AsyncSession = Depends(get_session)) -> TokenPairResponse:
    user = User(name=payload.name, email=payload.email.lower(), password_hash=hash_password(payload.password))
    session.add(user)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise EmailTakenError("An account with this email already exists")

    await session.refresh(user)
    return await _issue_token_pair(session, user)


@router.post("/login", response_model=TokenPairResponse)
async def login(payload: LoginRequest, session: AsyncSession = Depends(get_session)) -> TokenPairResponse:
    result = await session.execute(select(User).where(User.email == payload.email.lower()))
    user = result.scalar_one_or_none()

    if user is None or not verify_password(payload.password, user.password_hash):
        raise InvalidCredentialsError("Incorrect email or password")

    return await _issue_token_pair(session, user)


@router.post("/refresh", response_model=TokenPairResponse)
async def refresh(payload: RefreshRequest, session: AsyncSession = Depends(get_session)) -> TokenPairResponse:
    token_hash = hash_refresh_token(payload.refresh_token)
    result = await session.execute(select(RefreshToken).where(RefreshToken.token_hash == token_hash))
    token_row = result.scalar_one_or_none()

    if token_row is None:
        raise TokenInvalidError("Refresh token not recognized")

    now = datetime.now(timezone.utc)
    expires_at = token_row.expires_at.replace(tzinfo=timezone.utc)
    if expires_at < now:
        raise TokenInvalidError("Refresh token expired; please log in again")

    if token_row.revoked_at is not None:
        await _revoke_all_refresh_tokens(session, token_row.user_id)
        raise RefreshReusedError("This refresh token was already used; all sessions revoked")

    user = await session.get(User, token_row.user_id)
    if user is None:
        raise TokenInvalidError("User for this token no longer exists")

    access_token, access_expires_at = create_access_token(user.id)
    raw_refresh, refresh_hash = new_refresh_token()
    refresh_expires_at = now + timedelta(days=settings.refresh_token_expire_days)

    new_token_row = RefreshToken(user_id=user.id, token_hash=refresh_hash, expires_at=refresh_expires_at)
    session.add(new_token_row)
    await session.flush()

    token_row.revoked_at = now
    token_row.replaced_by_id = new_token_row.id
    await session.commit()

    expires_in = int((access_expires_at - datetime.now(timezone.utc)).total_seconds())
    return TokenPairResponse(
        access_token=access_token,
        refresh_token=raw_refresh,
        expires_in=expires_in,
        user=UserPublic.model_validate(user),
    )
