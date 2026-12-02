from datetime import UTC, datetime, timedelta

import pytest

from catalog.omdb import utc_now

NOON = datetime(2026, 12, 2, 12, tzinfo=UTC)


@pytest.fixture
def clock(app):
    """Set clock["now"] to move time."""
    clock = {"now": NOON}
    app.dependency_overrides[utc_now] = lambda: clock["now"]
    return clock


@pytest.fixture
def job(client, clock, enricher_secret):
    client.headers["Authorization"] = f"Bearer {enricher_secret}"
    return client


def reserve(job, limit=100):
    response = job.post("/omdb/reservations", json={"limit": limit})
    assert response.status_code == 200
    body = response.json()
    return [movie["tmdb_id"] for movie in body["movies"]], body["remaining_today"]


def add_movies(add_movie, count):
    for tmdb_id in range(1, count + 1):
        add_movie(tmdb_id, imdb_id=f"tt{tmdb_id}", tmdb_votes=10_000 - tmdb_id)


@pytest.mark.parametrize("header", [None, "Bearer wrong", "Basic dGVzdA=="])
@pytest.mark.parametrize("call", [("POST", "/omdb/reservations"), ("PUT", "/omdb/scores/1")])
def test_the_secret_is_required(client, call, header):
    headers = {"Authorization": header} if header else {}
    response = client.request(*call, json={"limit": 1}, headers=headers)
    assert response.status_code == 401
    assert response.json()["type"] == "urn:moviepilot:problem:unauthorized"
    assert response.headers["WWW-Authenticate"] == "Bearer"


def test_the_most_popular_movies_are_reserved_first_and_only_once(job, add_movie):
    add_movies(add_movie, 3)
    add_movie(50, "No IMDb id", tmdb_votes=99_999)
    assert reserve(job, 2) == ([1, 2], 998)
    assert reserve(job, 2) == ([3], 997)
    assert reserve(job, 2) == ([], 997)


def test_no_more_than_1000_calls_are_reserved_per_utc_day(job, add_movie, clock):
    add_movies(add_movie, 1005)
    reserved = [tmdb_id for _ in range(12) for tmdb_id in reserve(job)[0]]
    assert len(reserved) == len(set(reserved)) == 1000
    assert reserve(job) == ([], 0)

    clock["now"] = datetime(2026, 12, 2, 23, 59, tzinfo=UTC)
    assert reserve(job) == ([], 0)
    clock["now"] = datetime(2026, 12, 3, 0, 0, tzinfo=UTC)
    assert len(reserve(job, 5)[0]) == 5
    assert reserve(job, 1)[1] == 994


def test_a_movie_that_got_no_scores_is_offered_again_later(job, add_movie, clock):
    add_movies(add_movie, 3)
    assert reserve(job, 1) == ([1], 999)
    assert reserve(job, 1) == ([2], 998)
    clock["now"] += timedelta(hours=1)
    assert reserve(job) == ([1, 2, 3], 995)


def test_stored_scores_are_shown_and_the_movie_is_not_offered_again(job, add_movie, clock):
    add_movies(add_movie, 1)
    reserve(job)
    scores = {"imdb_rating": 7.9, "rt_score": 94, "metacritic": 81}
    assert job.put("/omdb/scores/1", json=scores).status_code == 204
    assert scores.items() <= job.get("/movies/1").json().items()
    clock["now"] += timedelta(days=30)
    assert reserve(job)[0] == []


def test_a_movie_omdb_does_not_have_is_not_offered_again(job, add_movie, clock):
    add_movies(add_movie, 1)
    reserve(job)
    assert job.put("/omdb/scores/1", json={}).status_code == 204
    clock["now"] += timedelta(days=30)
    assert reserve(job)[0] == []


def test_scores_for_an_unknown_movie_are_a_problem(job):
    response = job.put("/omdb/scores/1", json={})
    assert response.json()["type"] == "urn:moviepilot:problem:movie_not_found"
