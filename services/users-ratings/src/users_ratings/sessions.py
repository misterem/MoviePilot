"""Our own session token: a JWT in an HttpOnly cookie, so page scripts cannot read it.

Signed with JWT_SECRET (HS256), so other services that hold the secret can check it too.
Sign-out deletes the cookie; a copied token stays valid until it expires.
"""

from datetime import UTC, datetime, timedelta

import jwt
from fastapi import Response

COOKIE = "session"
LIFETIME = timedelta(days=7)
ISSUER = "moviepilot"


def issue(user_id: int, secret: str) -> str:
    now = datetime.now(UTC)
    payload = {"sub": str(user_id), "iat": now, "exp": now + LIFETIME, "iss": ISSUER}
    return jwt.encode(payload, secret, algorithm="HS256")


def read(token: str, secret: str) -> int | None:
    """The user id, or None if the token is not one of ours or has expired."""
    try:
        claims = jwt.decode(
            token,
            secret,
            algorithms=["HS256"],
            issuer=ISSUER,
            options={"require": ["exp", "iat", "iss", "sub"]},
        )
    except jwt.InvalidTokenError:
        return None
    sub = claims["sub"]
    return int(sub) if isinstance(sub, str) and sub.isascii() and sub.isdigit() else None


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
