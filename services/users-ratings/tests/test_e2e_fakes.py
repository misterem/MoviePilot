import pytest
from pydantic import ValidationError

from users_ratings.e2e import E2eGoogle
from users_ratings.google import GoogleVerifier, InvalidGoogleToken
from users_ratings.main import UsersRatingsSettings, create_app

SECRETS = {"JWT_SECRET": "x" * 32, "INTERNAL_SECRET": "internal", "DATABASE_URL": "postgresql://x"}


@pytest.fixture
def env(monkeypatch):
    for name, value in SECRETS.items():
        monkeypatch.setenv(name, value)
    return monkeypatch


def test_the_fake_signs_in_by_name():
    account = E2eGoogle().verify("e2e:dana")
    assert (account.sub, account.email, account.name) == ("e2e:dana", "dana@example.test", "Dana")


@pytest.mark.parametrize("credential", ["dana", "google:dana", "e2e:", "e2e:a@b.c"])
def test_the_fake_refuses_anything_else(credential):
    with pytest.raises(InvalidGoogleToken):
        E2eGoogle().verify(credential)


def test_fakes_refuse_to_start_with_secure_cookies(env):
    env.setenv("E2E_FAKES", "true")
    with pytest.raises(ValidationError, match="only for the test stack"):
        UsersRatingsSettings()


def test_fakes_are_off_unless_asked(env):
    env.setenv("COOKIE_SECURE", "false")
    assert isinstance(create_app().state.google, GoogleVerifier)
    env.setenv("E2E_FAKES", "true")
    assert isinstance(create_app().state.google, E2eGoogle)
