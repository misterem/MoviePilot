import copy
import json
import time
from collections.abc import Callable
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx2
import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete
from sqlalchemy.orm import Session

from ai.clients import CatalogClient, RecommenderClient, UsersRatingsClient
from ai.llm import ExplanationUnavailable, Generation, Reply
from ai.main import create_app
from ai.models import AgentUsage, DailyUsage, Explanation, ExplanationUsage

JWT_SECRET = "test-jwt-secret-that-is-at-least-32-bytes"
DANA, LEE = 1, 2
EX_MACHINA, ARRIVAL, HER, MOON, SAW = 264660, 329865, 152601, 17431, 176
GALAXY_QUEST, PALM_SPRINGS, SAFETY, INTERSTELLAR = 926, 587792, 84332, 157336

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
    GALAXY_QUEST: {
        "title": "Galaxy Quest",
        "year": 1999,
        "runtime": 102,
        "genres": ["Comedy", "Science Fiction"],
        "overview": "The cast of a space TV show is mistaken for real heroes by aliens.",
    },
    PALM_SPRINGS: {"title": "Palm Springs", "year": 2020, "runtime": 90, "genres": ["Comedy"]},
    SAFETY: {"title": "Safety Not Guaranteed", "year": 2012, "runtime": 86},
    INTERSTELLAR: {"title": "Interstellar", "year": 2014, "runtime": 169},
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
        # POST /rank answers these, best first, of the ids it is given.
        self.ranked = [
            {"tmdb_id": GALAXY_QUEST, "match_pct": 91, "method": "predicted", "similarity": 0.4},
            {"tmdb_id": PALM_SPRINGS, "match_pct": 84, "method": "predicted", "similarity": 0.3},
            {"tmdb_id": SAFETY, "match_pct": 80, "method": "predicted", "similarity": 0.35},
        ]
        self.ranks: list[dict] = []  # Each POST /rank: its query and body.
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
        if request.url.path.endswith("/rank"):
            body = json.loads(request.content)
            self.ranks.append({"query": dict(request.url.params), "body": body})
            items = [m for m in self.ranked if m["tmdb_id"] in body["ids"]][: body["limit"]]
            based_on = self.neighbours[: body.get("based_on", 0)]
            items = [m | {"based_on": based_on} for m in items]
            return httpx2.Response(200, json={"items": items, "method": "predicted"})
        tmdb_id = int(request.url.path.split("/")[-2])
        return httpx2.Response(200, json={"tmdb_id": tmdb_id, "items": self.neighbours})


class FakeCatalog:
    """Answers from MOVIES: GET /movies/{id}; GET /movies?query= (title words) or ?ids=; GET
    /movies/ids, every movie or `filtered` if set. Records the filters it is given. `down`
    fails to connect; `delay` slows each answer by that many seconds."""

    def __init__(self):
        self.down = False
        self.delay = 0.0
        self.filtered: list[int] | None = None
        self.filters: list[dict] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        if self.down:
            raise httpx2.ConnectError("fake outage")
        time.sleep(self.delay)
        path = request.url.path
        params = request.url.params
        if path == "/movies/ids":
            self.filters.append({k: params.get_list(k) for k in params})
            return httpx2.Response(200, json={"ids": self.filtered or list(MOVIES)})
        if path == "/movies":
            if params.get_list("ids"):
                found = [int(i) for i in params.get_list("ids") if int(i) in MOVIES]
            else:
                words = params.get("query", "").lower().split()
                found = [
                    i for i, m in MOVIES.items() if all(w in m["title"].lower() for w in words)
                ]
            items = [summary(i) for i in found]
            return httpx2.Response(
                200, json={"items": items, "total": len(items), "page": 1, "page_size": 24}
            )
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
        "runtime": movie.get("runtime", 108),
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


class FakeUsersRatings:
    """Answers GET /me/movies with `ratings` ({tmdb_id: stars}); `down` fails to connect."""

    def __init__(self):
        self.ratings = {ARRIVAL: 5, HER: 5, MOON: 4, SAW: 1} | {9000 + i: 3 for i in range(6)}
        self.down = False

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        if self.down:
            raise httpx2.ConnectError("fake outage")
        ratings = [
            {"tmdb_id": m, "stars": s, "updated_at": "2026-12-09T10:00:00Z"}
            for m, s in self.ratings.items()
        ]
        return httpx2.Response(200, json={"ratings": ratings, "watchlist": [], "not_seen": []})


class ScriptedChat:
    """Stands in for Claude with tools: answers each call with the next reply of `script` (a
    list of blocks, or an exception to raise). Records every call."""

    model = "fake-claude"

    def __init__(self):
        self.script: list[list[dict] | Exception] = []
        self.calls: list[dict] = []
        self.delay = 0.0

    def create(self, system, messages, tools, tool_choice, timeout) -> Reply:
        self.calls.append(
            {
                "system": system,
                "messages": copy.deepcopy(messages),
                "tools": [t["name"] for t in tools],
                "tool_choice": tool_choice,
                "timeout": timeout,
            }
        )
        time.sleep(self.delay)
        if not self.script:
            raise AssertionError("the model was called more often than scripted")
        reply = self.script.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return Reply(content=reply, stop_reason="tool_use")


class FakeObservation:
    def __init__(self, record: dict):
        self.record = record

    def update(self, **fields: Any) -> None:
        self.record.update(fields)


_current: ContextVar[str | None] = ContextVar("current_observation", default=None)


class FakeTracer:
    """Records every observation as a dict: name, type, the fields given and updated, and
    `parent`, the observation it was made in. Like Langfuse's, the current one is a context
    variable, so a thread sees it only if it runs in a copy of the context."""

    def __init__(self):
        self.observations: list[dict] = []

    @contextmanager
    def trace(self, name: str, user_id: int, input: Any, *, as_type: str = "span"):
        record = {"name": name, "type": "trace", "as_type": as_type, "user_id": user_id}
        record["input"] = input
        with self._current(record):
            yield FakeObservation(record)

    @contextmanager
    def span(self, name: str, *, as_type: str = "span", **fields: Any):
        record = {"name": name, "type": as_type} | fields
        with self._current(record):
            yield FakeObservation(record)

    @contextmanager
    def _current(self, record: dict):
        record["parent"] = _current.get()
        self.observations.append(record)
        token = _current.set(record["name"])
        try:
            yield
        finally:
            _current.reset(token)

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
def users_ratings():
    return FakeUsersRatings()


@pytest.fixture
def chat():
    return ScriptedChat()


@pytest.fixture
def tracer():
    return FakeTracer()


@pytest.fixture
def app(
    service_database, monkeypatch, recommender, catalog, users_ratings, explainer, chat, tracer
):
    monkeypatch.setenv("DATABASE_URL", service_database("ai"))
    monkeypatch.setenv("EXPLANATIONS_PER_HOUR", "3")
    monkeypatch.setenv("ASKS_PER_HOUR", "3")
    app = create_app()
    app.state.recommender = RecommenderClient(
        "http://recommender", httpx2.MockTransport(recommender)
    )
    app.state.catalog = CatalogClient("http://catalog", httpx2.MockTransport(catalog))
    app.state.users_ratings = UsersRatingsClient(
        "http://users-ratings", httpx2.MockTransport(users_ratings)
    )
    app.state.explainer = explainer
    app.state.chat = chat
    app.state.tracer = tracer
    with Session(app.state.engine) as session:
        session.execute(delete(Explanation))
        session.execute(delete(ExplanationUsage))
        session.execute(delete(DailyUsage))
        session.execute(delete(AgentUsage))
        session.commit()
    yield app
    app.state.engine.dispose()


@pytest.fixture
def as_user(app):
    def make(user_id: int) -> TestClient:
        return TestClient(app, cookies={"session": token(user_id)})

    return make
