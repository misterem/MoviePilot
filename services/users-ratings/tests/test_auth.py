from datetime import UTC, datetime, timedelta

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete
from sqlalchemy.orm import Session

from users_ratings.models import User
from users_ratings.sessions import COOKIE, LIFETIME

SECRET = "test-jwt-secret-that-is-at-least-32-bytes"


def assert_problem(response, status, code):
    assert response.status_code == status
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["type"] == f"urn:moviepilot:problem:{code}"


def test_config_gives_the_ui_the_google_client_id(client):
    assert client.get("/auth/config").json() == {
        "google_client_id": "test-client.apps.googleusercontent.com"
    }


def test_the_account_is_created_at_the_first_sign_in(client):
    response = client.post("/auth/google", json={"credential": "google:dana"})
    assert response.status_code == 200
    me = response.json()
    assert me == {"id": me["id"], "name": "User dana", "email": "dana@example.com"}
    assert client.get("/me").json() == me


def test_the_cookie_is_http_only_and_lasts_a_week(client):
    response = client.post("/auth/google", json={"credential": "google:dana"})
    cookie = response.headers["set-cookie"]
    assert cookie.startswith(f"{COOKIE}=")
    for part in ["HttpOnly", "SameSite=lax", "Path=/", f"Max-Age={7 * 24 * 3600}"]:
        assert part in cookie
    assert LIFETIME == timedelta(days=7)


def test_the_cookie_is_secure_unless_turned_off(make_app, monkeypatch):
    monkeypatch.setenv("COOKIE_SECURE", "true")
    response = TestClient(make_app()).post("/auth/google", json={"credential": "google:dana"})
    assert "Secure" in response.headers["set-cookie"]


def test_signing_in_again_finds_the_same_account_and_updates_its_name(client, google):
    first = client.post("/auth/google", json={"credential": "google:dana"}).json()
    google.names["dana"] = "Dana B."
    second = client.post("/auth/google", json={"credential": "google:dana"}).json()
    assert second == first | {"name": "Dana B."}


def test_two_accounts_are_kept_apart(sign_in):
    assert sign_in("dana").get("/me").json()["name"] == "User dana"
    assert sign_in("lee").get("/me").json()["name"] == "User lee"


def test_a_token_google_rejects_does_not_sign_in(client):
    response = client.post("/auth/google", json={"credential": "forged"})
    assert_problem(response, 401, "invalid_google_token")
    assert "set-cookie" not in response.headers


def test_google_down_is_a_503(client, google):
    google.down = True
    assert_problem(
        client.post("/auth/google", json={"credential": "google:dana"}), 503, "google_unavailable"
    )


def test_without_a_client_id_sign_in_is_off(make_app, monkeypatch, google):
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "")
    client = TestClient(make_app())
    assert client.get("/auth/config").json() == {"google_client_id": None}
    google.down = True  # Never asked.
    response = client.post("/auth/google", json={"credential": "google:dana"})
    assert_problem(response, 503, "sign_in_not_configured")


def test_a_form_from_another_site_cannot_sign_in(client):
    """A cross-site form can send text/plain, but not application/json."""
    response = client.post(
        "/auth/google",
        content='{"credential": "google:dana"}',
        headers={"content-type": "text/plain"},
    )
    assert response.status_code == 422
    assert "set-cookie" not in response.headers


def test_sign_out_ends_the_session(sign_in):
    client = sign_in()
    response = client.post("/auth/sign-out")
    assert response.status_code == 204
    assert "Max-Age=0" in response.headers["set-cookie"]
    assert_problem(client.get("/me"), 401, "not_signed_in")


def token(sub="1", secret=SECRET, expires_in=timedelta(hours=1), **claims):
    now = datetime.now(UTC)
    payload = {"sub": sub, "iat": now, "exp": now + expires_in, "iss": "moviepilot"} | claims
    return jwt.encode(payload, secret, algorithm="HS256")


@pytest.mark.parametrize(
    "cookie",
    [
        None,
        "garbage",
        token(expires_in=timedelta(seconds=-1)),
        token(secret="another-secret-that-is-also-32-bytes-long"),
        token(iss="someone-else"),
        token(sub="not-a-number"),
        jwt.encode({"sub": "1"}, SECRET, algorithm="HS256"),
    ],
    ids=["none", "garbage", "expired", "wrong secret", "wrong issuer", "bad sub", "no expiry"],
)
def test_me_needs_a_valid_session(client, cookie):
    if cookie:
        client.cookies.set(COOKIE, cookie)
    assert_problem(client.get("/me"), 401, "not_signed_in")


def test_a_session_for_an_account_that_is_gone_is_refused(sign_in, app):
    client = sign_in()
    with Session(app.state.engine) as session:
        session.execute(delete(User))
        session.commit()
    assert_problem(client.get("/me"), 401, "not_signed_in")
