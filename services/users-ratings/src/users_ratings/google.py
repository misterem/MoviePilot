"""Checks a Google ID token from the sign-in button. Tests replace GoogleVerifier with a fake."""

from collections.abc import Callable
from typing import Any, NamedTuple, Protocol

import jwt

KEYS_URL = "https://www.googleapis.com/oauth2/v3/certs"
ISSUERS = ["accounts.google.com", "https://accounts.google.com"]


class GoogleAccount(NamedTuple):
    sub: str
    email: str
    name: str


class InvalidGoogleToken(Exception):
    """Forged, expired, or made for another app."""


class GoogleUnavailable(Exception):
    """Google's keys could not be fetched, so no token can be checked."""


class Verifier(Protocol):
    def verify(self, credential: str) -> GoogleAccount: ...


class GoogleVerifier:
    def __init__(self, client_id: str, find_key: Callable[[str], Any]):
        self.client_id = client_id
        self._find_key = find_key

    @classmethod
    def from_google(cls, client_id: str) -> "GoogleVerifier":
        # Google rotates its keys every few weeks; an unknown key id makes PyJWT fetch them again.
        client = jwt.PyJWKClient(KEYS_URL, cache_jwk_set=True, lifespan=3600, timeout=5)
        verifier = cls(client_id, lambda token: client.get_signing_key_from_jwt(token).key)
        verifier.jwks_client = client
        return verifier

    def verify(self, credential: str) -> GoogleAccount:
        try:
            key = self._find_key(credential)
            claims = jwt.decode(
                credential,
                key,
                algorithms=["RS256"],
                audience=self.client_id,
                issuer=ISSUERS,
                options={"require": ["exp", "iat", "iss", "aud", "sub"]},
            )
        except jwt.PyJWKClientConnectionError as error:
            raise GoogleUnavailable(str(error)) from None
        except (jwt.PyJWKClientError, jwt.InvalidTokenError) as error:
            raise InvalidGoogleToken(str(error)) from None
        sub, email = claims.get("sub"), claims.get("email")
        if not isinstance(sub, str) or not sub or not isinstance(email, str):
            raise InvalidGoogleToken("the token has no account id or email")
        name = claims.get("name")
        return GoogleAccount(sub=sub, email=email, name=name if isinstance(name, str) else email)
