"""Who may call: users-ratings with the internal secret, or signed-in users for their own data."""

import secrets
from typing import Annotated

from fastapi import Depends, HTTPException, Path, Request
from fastapi.security import APIKeyCookie, HTTPAuthorizationCredentials, HTTPBearer

from moviepilot_common import ProblemError, sessions

MAX_ID = 2**31 - 1
UserId = Annotated[int, Path(ge=1, le=MAX_ID)]
# Documents the cookie in the contract. Missing or wrong is our own 401 problem below.
session_cookie = APIKeyCookie(name=sessions.COOKIE, auto_error=False)


def require_internal_secret(
    request: Request,
    credentials: Annotated[
        HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))
    ],
) -> None:
    """Caddy forwards every path, so the browser could reach this too; only users-ratings knows
    the secret. Compared in constant time, so the answer's timing gives nothing away."""
    given = credentials.credentials if credentials else ""
    expected = request.app.state.settings.internal_secret
    if not secrets.compare_digest(given.encode(), expected.encode()):
        raise HTTPException(401, "Wrong or missing secret", {"WWW-Authenticate": "Bearer"})


def require_own_profile(
    user_id: UserId,
    request: Request,
    token: Annotated[str | None, Depends(session_cookie)],
) -> int:
    """The user in the path, if it is the signed-in user."""
    signed_in = sessions.read(token, request.app.state.settings.jwt_secret) if token else None
    if signed_in is None:
        raise ProblemError(401, "not_signed_in", "Sign in first")
    if signed_in != user_id:
        raise ProblemError(403, "not_your_profile", "You can only see your own recommendations")
    return user_id


OwnUserId = Annotated[int, Depends(require_own_profile)]
