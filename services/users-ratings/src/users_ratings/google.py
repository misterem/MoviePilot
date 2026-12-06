"""Checks a Google ID token from the sign-in button. Tests replace GoogleVerifier with a fake."""

import threading
import time
from collections.abc import Callable
from typing import Any, NamedTuple, Protocol

import jwt

KEYS_URL = "https://www.googleapis.com/oauth2/v3/certs"
# Google rotates its keys every few weeks and publishes the next one in advance.
KEEP_KEYS_FOR = 3600
# An unknown key id may be a new Google key, so fetch again, but not more often than this:
# otherwise anyone could make us call Google once per forged token.
REFETCH_AFTER = 60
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


class GoogleKeys:
    """Google's public keys by key id, fetched when needed and kept for an hour."""

    def __init__(
        self, fetch: Callable[[], dict[str, Any]], clock: Callable[[], float] = time.monotonic
    ):
        self._fetch = fetch
        self._clock = clock
        self._keys: dict[str, Any] = {}
        self._fetched_at: float | None = None
        self._lock = threading.Lock()

    def find(self, token: str) -> Any:
        kid = jwt.get_unverified_header(token).get("kid")
        with self._lock:
            age = None if self._fetched_at is None else self._clock() - self._fetched_at
            if (
                age is None
                or age >= KEEP_KEYS_FOR
                or (kid not in self._keys and age >= REFETCH_AFTER)
            ):
                self._keys = self._fetch()
                self._fetched_at = self._clock()
            if kid not in self._keys:
                raise jwt.PyJWKClientError(f"No Google key with id {kid!r}")
            return self._keys[kid]


class GoogleVerifier:
    def __init__(self, client_id: str, find_key: Callable[[str], Any]):
        self.client_id = client_id
        self._find_key = find_key

    @classmethod
    def from_google(cls, client_id: str) -> "GoogleVerifier":
        # GoogleKeys does the caching, so the client fetches every time it is asked.
        client = jwt.PyJWKClient(KEYS_URL, cache_jwk_set=False, timeout=5)
        keys = GoogleKeys(lambda: {key.key_id: key.key for key in client.get_jwk_set().keys})
        verifier = cls(client_id, keys.find)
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
