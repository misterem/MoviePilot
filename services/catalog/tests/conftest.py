from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from catalog.main import create_app
from catalog.models import Movie, OmdbUsage
from catalog.search import normalize


@pytest.fixture
def app(service_database, monkeypatch):
    """The catalog app with empty tables."""
    monkeypatch.setenv("DATABASE_URL", service_database("catalog"))
    app = create_app()
    with Session(app.state.engine) as session:
        session.execute(delete(Movie))
        session.execute(delete(OmdbUsage))
        session.commit()
    yield app
    app.state.engine.dispose()


@pytest.fixture
def client(app):
    return TestClient(app)


@pytest.fixture
def add_movie(app):
    def add(tmdb_id: int, title: str = "Movie", **fields) -> None:
        defaults = {
            "search_text": normalize(title),
            "genres": [],
            "cast": [],
            "tmdb_votes": 0,
            "tmdb_fetched_at": datetime.now(UTC),
        }
        with Session(app.state.engine) as session:
            session.add(Movie(tmdb_id=tmdb_id, title=title, **(defaults | fields)))
            session.commit()

    return add


@pytest.fixture
def stored(app):
    """All movies in the database, by id."""

    def get() -> dict[int, Movie]:
        with Session(app.state.engine) as session:
            return {movie.tmdb_id: movie for movie in session.scalars(select(Movie))}

    return get
