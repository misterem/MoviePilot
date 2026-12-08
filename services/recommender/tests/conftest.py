import hashlib
import os
from datetime import UTC, datetime, timedelta

import httpx2
import jwt
import numpy as np
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete
from sqlalchemy.orm import Session

from recommender.main import create_app
from recommender.mf import Model, save_model
from recommender.model_file import reload_model
from recommender.models import DIMENSIONS, MovieVector, Recommendation, TasteProfile
from recommender.users_ratings import UsersRatingsClient
from recommender.vectors import recenter, save_embedding

JWT_SECRET = "test-jwt-secret-that-is-at-least-32-bytes"
INTERNAL_SECRET = "test-internal-secret"


class FakeEmbedder:
    """Gives every text a fixed vector of length 1, made from a hash of the text, so tests need
    no Bedrock. `vectors` sets chosen ones; `down` fails like a Bedrock outage."""

    def __init__(self):
        self.vectors: dict[str, np.ndarray] = {}
        self.calls: list[str] = []
        self.down = False

    def embed(self, text: str) -> list[float]:
        from recommender.embed import EmbeddingUnavailable

        if self.down:
            raise EmbeddingUnavailable("fake outage")
        self.calls.append(text)
        if text in self.vectors:
            return self.vectors[text].tolist()
        seed = int.from_bytes(hashlib.sha256(text.encode()).digest()[:8])
        vector = np.random.default_rng(seed).normal(size=DIMENSIONS)
        return (vector / np.linalg.norm(vector)).tolist()


class FakeUsersRatings:
    """Answers GET /me/movies for the cookie's user. `answers` is that body; `down` fails."""

    def __init__(self):
        self.answers = {"ratings": [], "watchlist": [], "not_seen": []}
        self.down = False
        self.cookies: list[str] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        if self.down:
            raise httpx2.ConnectError("fake outage")
        assert request.url.path == "/me/movies"
        self.cookies.append(request.headers.get("cookie", ""))
        return httpx2.Response(200, json=self.answers)


def token(user_id: int, secret: str = JWT_SECRET, **changes) -> str:
    now = datetime.now(UTC)
    claims = {"sub": str(user_id), "iat": now, "exp": now + timedelta(days=1), "iss": "moviepilot"}
    return jwt.encode(claims | changes, secret, algorithm="HS256")


@pytest.fixture(autouse=True)
def recommender_secrets(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", JWT_SECRET)
    monkeypatch.setenv("INTERNAL_SECRET", INTERNAL_SECRET)


@pytest.fixture(autouse=True)
def no_model(monkeypatch, tmp_path):
    """No v2 model file unless a test writes one (see `use_model`)."""
    monkeypatch.setenv("MODEL_PATH", str(tmp_path / "models" / "collaborative.npz"))


@pytest.fixture
def make_token():
    return token


@pytest.fixture
def users_ratings():
    return FakeUsersRatings()


@pytest.fixture
def embedder():
    return FakeEmbedder()


@pytest.fixture
def app(service_database, monkeypatch, users_ratings):
    """The recommender with empty tables."""
    monkeypatch.setenv("DATABASE_URL", service_database("recommender"))
    # Its background thread would race the tests' own writes; tests call it directly.
    monkeypatch.setattr("recommender.main._start_up", lambda engine: None)
    app = create_app()
    app.state.users_ratings = UsersRatingsClient(
        "http://users-ratings", httpx2.MockTransport(users_ratings)
    )
    with Session(app.state.engine) as session:
        for model in (Recommendation, TasteProfile, MovieVector):
            session.execute(delete(model))
        session.commit()
    yield app
    app.state.engine.dispose()


@pytest.fixture
def engine(app):
    return app.state.engine


@pytest.fixture
def add_movies(engine):
    """Stores movies with the given vectors, most popular first, then centers them as the embed
    job does. Returns their ids."""

    def add(vectors: dict[int, np.ndarray]) -> list[int]:
        with Session(engine) as session:
            for rank, (tmdb_id, vector) in enumerate(vectors.items(), start=1):
                save_embedding(session, tmdb_id, rank, f"hash-{tmdb_id}", vector.tolist())
            recenter(session)
            session.commit()
        return list(vectors)

    return add


@pytest.fixture
def internal(app):
    """A client that calls as users-ratings does."""
    return TestClient(app, headers={"Authorization": f"Bearer {INTERNAL_SECRET}"})


@pytest.fixture
def as_user(app):
    """Returns a function: user id -> a client with that user's session cookie."""

    def make(user_id: int) -> TestClient:
        return TestClient(app, cookies={"session": token(user_id)})

    return make


@pytest.fixture
def recompute(internal):
    """Sends a user's ratings, {tmdb_id: stars}, as users-ratings does: read now, unless
    `as_of` says when."""

    def send(user_id: int, ratings: dict[int, int], as_of: datetime | None = None):
        body = {
            "ratings": [{"tmdb_id": m, "stars": s} for m, s in ratings.items()],
            "as_of": (as_of or datetime.now(UTC)).isoformat(),
        }
        response = internal.post(f"/profiles/{user_id}/recompute", json=body)
        assert response.status_code == 204, response.text
        return response

    return send


@pytest.fixture
def use_model():
    """Writes a model file where the recommender looks for it, and loads it as a restart would
    (tests of the start-up itself call `_start_up`)."""

    def write(model: Model) -> None:
        path = os.environ["MODEL_PATH"]
        os.makedirs(os.path.dirname(path), exist_ok=True)
        save_model(path, model, {})
        reload_model()

    return write
