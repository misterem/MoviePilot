import json
from datetime import UTC, datetime
from pathlib import Path

from catalog.fixture import load

NOW = datetime(2026, 12, 9, tzinfo=UTC)
E2E_MOVIES = Path(__file__).parents[3] / "e2e" / "movies.json"


def test_the_end_to_end_movies_load_like_seeded_ones(app, stored):
    assert load(app.state.engine, E2E_MOVIES, NOW) == 60
    movies = stored()
    first = json.loads(E2E_MOVIES.read_text())[0]
    movie = movies[first["id"]]
    assert movie.title == first["title"]
    assert movie.genres == [g["name"] for g in first["genres"]]
    assert movie.director and movie.cast and movie.search_text


def test_loading_twice_changes_nothing(app, stored):
    load(app.state.engine, E2E_MOVIES, NOW)
    load(app.state.engine, E2E_MOVIES, NOW)
    assert len(stored()) == 60
