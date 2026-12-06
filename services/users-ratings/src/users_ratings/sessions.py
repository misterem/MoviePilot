"""Our own session token: a JWT in an HttpOnly cookie, so page scripts cannot read it.

Signed with JWT_SECRET (HS256); `read` lives in moviepilot_common, so other services check it too.
Sign-out deletes the cookie; a copied token stays valid until it expires.
"""

from datetime import UTC, datetime, timedelta

import jwt
from fastapi import Response

from moviepilot_common.sessions import COOKIE, ISSUER, read

__all__ = ["COOKIE", "delete_cookie", "issue", "read", "set_cookie"]

LIFETIME = timedelta(days=7)


def issue(user_id: int, secret: str) -> str:
    now = datetime.now(UTC)
    payload = {"sub": str(user_id), "iat": now, "exp": now + LIFETIME, "iss": ISSUER}
    return jwt.encode(payload, secret, algorithm="HS256")


def set_cookie(response: Response, token: str, secure: bool) -> None:
    response.set_cookie(
        COOKIE,
        token,
        max_age=int(LIFETIME.total_seconds()),
        path="/",
        httponly=True,
        # Lax: not sent with requests from other sites, except when following a link here.
        samesite="lax",
        secure=secure,
    )


def delete_cookie(response: Response, secure: bool) -> None:
    response.delete_cookie(COOKIE, path="/", httponly=True, samesite="lax", secure=secure)
