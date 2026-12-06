"""The real verifier, against keys made here instead of Google's."""

from datetime import UTC, datetime, timedelta

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from users_ratings.google import (
    REFETCH_AFTER,
    GoogleAccount,
    GoogleKeys,
    GoogleUnavailable,
    GoogleVerifier,
    InvalidGoogleToken,
)

CLIENT_ID = "test-client.apps.googleusercontent.com"
GOOGLE_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


def google_token(key=GOOGLE_KEY, expires_in=timedelta(hours=1), **claims):
    now = datetime.now(UTC)
    payload = {
        "iss": "https://accounts.google.com",
        "aud": CLIENT_ID,
        "sub": "1234567890",
        "email": "dana@example.com",
        "name": "Dana",
        "iat": now,
        "exp": now + expires_in,
    } | claims
    return jwt.encode(payload, key, algorithm="RS256", headers={"kid": "key-1"})


def verifier(find_key=None):
    return GoogleVerifier(CLIENT_ID, find_key or (lambda token: GOOGLE_KEY.public_key()))


def test_a_valid_token_gives_the_account():
    account = verifier().verify(google_token())
    assert account == GoogleAccount(sub="1234567890", email="dana@example.com", name="Dana")


def test_both_issuer_spellings_are_accepted():
    assert verifier().verify(google_token(iss="accounts.google.com")).sub == "1234567890"


def test_without_a_name_the_email_is_used():
    payload_without_name = google_token(name=None)
    assert verifier().verify(payload_without_name).name == "dana@example.com"


@pytest.mark.parametrize(
    "token",
    [
        google_token(aud="another-app.apps.googleusercontent.com"),
        google_token(iss="https://evil.example.com"),
        google_token(expires_in=timedelta(seconds=-1)),
        google_token(key=OTHER_KEY),
        google_token(sub=None),
        google_token(email=None),
        "not.a.token",
        "",
    ],
    ids=["audience", "issuer", "expired", "signature", "no sub", "no email", "garbage", "empty"],
)
def test_a_bad_token_is_rejected(token):
    with pytest.raises(InvalidGoogleToken):
        verifier().verify(token)


def test_an_unknown_key_is_rejected():
    def find_key(token):
        raise jwt.PyJWKClientError("Unable to find a signing key that matches")

    with pytest.raises(InvalidGoogleToken):
        verifier(find_key).verify(google_token())


def test_keys_that_cannot_be_fetched_mean_google_is_unavailable():
    def find_key(token):
        raise jwt.PyJWKClientConnectionError("Fail to fetch data from the url")

    with pytest.raises(GoogleUnavailable):
        verifier(find_key).verify(google_token())


def test_the_real_key_lookup_has_a_timeout():
    client = GoogleVerifier.from_google(CLIENT_ID).jwks_client
    assert client.uri == "https://www.googleapis.com/oauth2/v3/certs"
    assert client.timeout <= 5


class FakeKeySource:
    """Google's key list, counting fetches. `kid` is the id Google currently publishes."""

    def __init__(self):
        self.fetches = 0
        self.kid = "key-1"

    def __call__(self):
        self.fetches += 1
        return {self.kid: GOOGLE_KEY.public_key()}


def test_keys_are_fetched_once_and_reused():
    source = FakeKeySource()
    keys = GoogleKeys(source, clock=lambda: 0.0)
    for _ in range(3):
        assert verifier(keys.find).verify(google_token()).sub == "1234567890"
    assert source.fetches == 1


def test_unknown_key_ids_refetch_at_most_once_a_minute():
    """Tokens with made-up key ids must not make us call Google for each one."""
    source = FakeKeySource()
    now = {"t": 0.0}
    keys = GoogleKeys(source, clock=lambda: now["t"])
    forged = jwt.encode({"sub": "x"}, OTHER_KEY, algorithm="RS256", headers={"kid": "made-up"})
    for _ in range(5):
        with pytest.raises(jwt.PyJWKClientError):
            keys.find(forged)
    assert source.fetches == 1
    now["t"] += REFETCH_AFTER + 1
    with pytest.raises(jwt.PyJWKClientError):
        keys.find(forged)
    assert source.fetches == 2


def test_a_new_google_key_is_picked_up():
    source = FakeKeySource()
    now = {"t": 0.0}
    keys = GoogleKeys(source, clock=lambda: now["t"])
    keys.find(google_token())
    source.kid = "key-2"  # Google rotated its keys.
    now["t"] += REFETCH_AFTER + 1
    rotated = jwt.encode({"sub": "x"}, GOOGLE_KEY, algorithm="RS256", headers={"kid": "key-2"})
    assert keys.find(rotated) is not None
