import httpx2
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete
from sqlalchemy.orm import Session

from users_ratings.google import GoogleAccount, GoogleUnavailable, InvalidGoogleToken
from users_ratings.main import create_app
from users_ratings.models import User
from users_ratings.recommender import RecommenderClient

CLIENT_ID = "test-client.apps.googleusercontent.com"


class FakeGoogle:
    """Accepts "google:<sub>" as a valid token for that account. Set `down` to fail like a
    Google outage."""

    def __init__(self):
        self.down = False
        self.names: dict[str, str] = {}

    def verify(self, credential: str) -> GoogleAccount:
        if self.down:
            raise GoogleUnavailable("fake outage")
        if not credential.startswith("google:"):
            raise InvalidGoogleToken("not a fake token")
        sub = credential.removeprefix("google:")
        return GoogleAccount(
            sub=sub, email=f"{sub}@example.com", name=self.names.get(sub, f"User {sub}")
        )


class FakeRecommender:
    """Records recompute calls. `answer` is a status code, or an exception to raise."""

    def __init__(self):
        self.calls: list[httpx2.Request] = []
        self.answer: int | Exception = 202

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.calls.append(request)
        if isinstance(self.answer, Exception):
            raise self.answer
        return httpx2.Response(self.answer)


@pytest.fixture
def google():
    return FakeGoogle()


@pytest.fixture
def recommender():
    return FakeRecommender()


@pytest.fixture
def make_app(service_database, monkeypatch, google, recommender):
    """Returns a function that starts a new app on the same database, like a restart."""
    monkeypatch.setenv("DATABASE_URL", service_database("users-ratings"))
    monkeypatch.setenv("GOOGLE_CLIENT_ID", CLIENT_ID)
    # The test client talks plain http, where a browser would not send a Secure cookie.
    monkeypatch.setenv("COOKIE_SECURE", "false")
    apps = []

    def make():
        app = create_app()
        app.state.google = google
        app.state.recommender = RecommenderClient(
            "http://recommender", "test-internal-secret", httpx2.MockTransport(recommender)
        )
        apps.append(app)
        return app

    yield make
    for app in apps:
        app.state.engine.dispose()


@pytest.fixture
def app(make_app):
    """The app with empty tables."""
    app = make_app()
    with Session(app.state.engine) as session:
        session.execute(delete(User))  # The other tables follow by cascade.
        session.commit()
    return app


@pytest.fixture
def client(app):
    return TestClient(app)


@pytest.fixture
def sign_in(app):
    """Returns a function: Google sub -> a client signed in as that account."""

    def sign_in(sub: str = "dana") -> TestClient:
        client = TestClient(app)
        response = client.post("/auth/google", json={"credential": f"google:{sub}"})
        assert response.status_code == 200
        return client

    return sign_in
