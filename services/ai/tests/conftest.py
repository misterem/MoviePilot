import time
from collections.abc import Callable
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx2
import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete
from sqlalchemy.orm import Session

from ai.clients import CatalogClient, RecommenderClient
from ai.llm import ExplanationUnavailable, Generation
from ai.main import create_app
from ai.models import Explanation, ExplanationUsage

JWT_SECRET = "test-jwt-secret-that-is-at-least-32-bytes"
DANA, LEE = 1, 2
EX_MACHINA, ARRIVAL, HER, MOON, SAW = 264660, 329865, 152601, 17431, 176

MOVIES = {
    EX_MACHINA: {
        "title": "Ex Machina",
        "year": 2015,
        "genres": ["Drama", "Science Fiction"],
        "director": "Alex Garland",
        "cast": ["Domhnall Gleeson", "Alicia Vikander", "Oscar Isaac"],
        "overview": "A programmer is invited to test whether a robot can truly think.",
    },
    ARRIVAL: {"title": "Arrival", "year": 2016},
    HER: {"title": "Her", "year": 2013},
    MOON: {"title": "Moon", "year": 2009},
    SAW: {"title": "Saw", "year": 2004},
}


def token(user_id: int) -> str:
    now = datetime.now(UTC)
    claims = {"sub": str(user_id), "iat": now, "exp": now + timedelta(days=1), "iss": "moviepilot"}
    return jwt.encode(claims, JWT_SECRET, algorithm="HS256")


class FakeRecommender:
    """Answers GET /recommendations/{user}/movies/{id}/neighbours. `neighbours` is the body's
    items; `problem` answers with that status instead; `down` fails to connect."""

    def __init__(self):
        self.neighbours = [
            {"tmdb_id": ARRIVAL, "stars": 5, "similarity": 0.61},
            {"tmdb_id": HER, "stars": 5, "similarity": 0.55},
            {"tmdb_id": MOON, "stars": 4, "similarity": 0.52},
        ]
        self.problem: tuple[int, str] | None = None
        self.down = False
        self.cookies: list[str] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        if self.down:
            raise httpx2.ConnectError("fake outage")
        self.cookies.append(request.headers.get("cookie", ""))
        if self.problem:
            status, code = self.problem
            body = {"type": f"urn:moviepilot:problem:{code}", "title": code, "status": status}
            body["detail"] = "Rate 3 more movies to open your list"
            return httpx2.Response(status, json=body)
        tmdb_id = int(request.url.path.split("/")[-2])
        return httpx2.Response(200, json={"tmdb_id": tmdb_id, "items": self.neighbours})


class FakeCatalog:
    """Answers GET /movies/{id} from MOVIES; `down` fails to connect; `delay` slows each
    answer by that many seconds."""

    def __init__(self):
        self.down = False
        self.delay = 0.0

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        if self.down:
            raise httpx2.ConnectError("fake outage")
        time.sleep(self.delay)
        path = request.url.path
        tmdb_id = int(path.rsplit("/", 1)[1])
        if tmdb_id not in MOVIES:
            body = {"type": "urn:moviepilot:problem:movie_not_found", "title": "Not", "status": 404}
            return httpx2.Response(404, json=body)
        return httpx2.Response(200, json=detail(tmdb_id))


def summary(tmdb_id: int) -> dict:
    movie = MOVIES[tmdb_id]
    return {
        "tmdb_id": tmdb_id,
        "title": movie["title"],
        "year": movie.get("year"),
        "poster_path": None,
        "imdb_rating": None,
    }


def detail(tmdb_id: int) -> dict:
    movie = MOVIES[tmdb_id]
    return summary(tmdb_id) | {
        "imdb_id": None,
        "runtime": 108,
        "genres": movie.get("genres", []),
        "director": movie.get("director"),
        "cast": movie.get("cast", []),
        "overview": movie.get("overview"),
        "tmdb_score": None,
        "metacritic": None,
    }


class FakeExplainer:
    """Stands in for Claude on Bedrock. Records each prompt; `down` fails like an outage;
    `delay` makes each call take that many seconds; `during` runs inside each call."""

    model = "fake-claude"

    def __init__(self):
        self.prompts: list[tuple[str, str]] = []
        self.down = False
        self.delay = 0.0
        self.during: Callable[[], None] = lambda: None
        self.answer: str | None = None  # Instead of the numbered one.

    def explain(self, system: str, user: str) -> Generation:
        self.during()
        time.sleep(self.delay)
        if self.down:
            raise ExplanationUnavailable("ThrottlingException")
        self.prompts.append((system, user))
        text = self.answer or f"You gave Arrival 5 stars. Explanation number {len(self.prompts)}."
        return Generation(text=text, model=self.model, input_tokens=700, output_tokens=40)


class FakeObservation:
    def __init__(self, record: dict):
        self.record = record

    def update(self, **fields: Any) -> None:
        self.record.update(fields)


class FakeTracer:
    """Records every observation as a dict: name, type, the fields given and updated."""

    def __init__(self):
        self.observations: list[dict] = []

    @contextmanager
    def trace(self, name: str, user_id: int, input: Any):
        record = {"name": name, "type": "trace", "user_id": user_id, "input": input}
        self.observations.append(record)
        yield FakeObservation(record)

    @contextmanager
    def span(self, name: str, *, as_type: str = "span", **fields: Any):
        record = {"name": name, "type": as_type} | fields
        self.observations.append(record)
        yield FakeObservation(record)

    def named(self, name: str) -> list[dict]:
        return [o for o in self.observations if o["name"] == name]


@pytest.fixture
def recommender():
    return FakeRecommender()


@pytest.fixture
def catalog():
    return FakeCatalog()


@pytest.fixture
def explainer():
    return FakeExplainer()


@pytest.fixture
def tracer():
    return FakeTracer()


@pytest.fixture
def app(service_database, monkeypatch, recommender, catalog, explainer, tracer):
    monkeypatch.setenv("DATABASE_URL", service_database("ai"))
    monkeypatch.setenv("EXPLANATIONS_PER_HOUR", "3")
    app = create_app()
    app.state.recommender = RecommenderClient(
        "http://recommender", httpx2.MockTransport(recommender)
    )
    app.state.catalog = CatalogClient("http://catalog", httpx2.MockTransport(catalog))
    app.state.explainer = explainer
    app.state.tracer = tracer
    with Session(app.state.engine) as session:
        session.execute(delete(Explanation))
        session.execute(delete(ExplanationUsage))
        session.commit()
    yield app
    app.state.engine.dispose()


@pytest.fixture
def as_user(app):
    def make(user_id: int) -> TestClient:
        return TestClient(app, cookies={"session": token(user_id)})

    return make
