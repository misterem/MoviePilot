"""Our session token, checked by every service: a JWT that users-ratings puts in an HttpOnly
cookie after Google sign-in. Signed with JWT_SECRET (HS256), which every service that checks
it holds.
"""

import jwt

COOKIE = "session"
ISSUER = "moviepilot"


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
