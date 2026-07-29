import jwt
from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from .db import get_session
from .errors import TokenExpiredError, TokenInvalidError
from .models import User
from .security import decode_access_token

# Read JWT token from the Authorization header

# Authenticate the user using the access token

# Decode and validate the JWT token

# Fetch the logged-in user from the database

# Return the authenticated user

# Handle pagination parameters

# Calculate the starting index for pagination
bearer_scheme = HTTPBearer(auto_error=False)


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    session: AsyncSession = Depends(get_session),
) -> User:
    if credentials is None:
        raise TokenInvalidError("Missing bearer token")

    token = credentials.credentials

    try:
        payload = decode_access_token(token)
    except jwt.ExpiredSignatureError:
        raise TokenExpiredError("Access token expired")
    except jwt.InvalidTokenError:
        raise TokenInvalidError("Invalid access token")

    if payload.get("type") != "access":
        raise TokenInvalidError("Wrong token type for this endpoint")

    user = await session.get(User, int(payload["sub"]))
    if user is None:
        raise TokenInvalidError("User for this token no longer exists")

    return user


class PageParams:
    def __init__(self, page: int = 1, page_size: int = 20):
        self.page = max(page, 1)
        self.page_size = min(max(page_size, 1), 100)

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.page_size
