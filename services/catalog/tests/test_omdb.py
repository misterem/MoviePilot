from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.orm import Session

from catalog.models import Movie, OmdbUsage
from catalog.omdb import DAILY_LIMIT, utc_now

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


def reserve(job, limit=20):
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
    assert reserve(job, 2) == ([1, 2], 978)
    assert reserve(job, 2) == ([3], 977)
    assert reserve(job, 2) == ([], 977)


def test_at_most_980_calls_are_reserved_per_utc_day(job, add_movie, clock):
    """The last 20 of OMDB's 1,000 are kept for a reservation that is used after midnight."""
    add_movies(add_movie, 1000)
    reserved = [tmdb_id for _ in range(51) for tmdb_id in reserve(job)[0]]
    assert len(reserved) == len(set(reserved)) == 980
    assert reserve(job) == ([], 0)

    clock["now"] = datetime(2026, 12, 2, 23, 59, tzinfo=UTC)
    assert reserve(job) == ([], 0)
    clock["now"] = datetime(2026, 12, 3, 0, 0, tzinfo=UTC)
    movies, remaining = reserve(job, 5)
    assert (len(movies), remaining) == (5, 975)


def test_a_day_that_is_already_over_the_limit_gets_nothing(job, app, add_movie):
    add_movies(add_movie, 1)
    with Session(app.state.engine) as session:
        session.add(OmdbUsage(day=NOON.date(), calls=1000))
        session.commit()
    assert reserve(job) == ([], 0)


def test_jobs_running_at_once_share_the_limit_and_get_different_movies(job, app, add_movie):
    add_movies(add_movie, 200)
    with Session(app.state.engine) as session:
        session.add(OmdbUsage(day=NOON.date(), calls=DAILY_LIMIT - 50))
        session.commit()
    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(lambda _: reserve(job, 10)[0], range(8)))
    reserved = [tmdb_id for movies in results for tmdb_id in movies]
    assert len(reserved) == len(set(reserved)) == 50


def test_a_movie_that_got_no_scores_is_offered_again_later(job, add_movie, clock):
    add_movies(add_movie, 3)
    assert reserve(job, 1) == ([1], 979)
    assert reserve(job, 1) == ([2], 978)
    clock["now"] += timedelta(hours=1)
    assert reserve(job) == ([1, 2, 3], 975)


def test_stored_scores_are_shown_and_the_movie_is_not_offered_again(job, add_movie, clock):
    add_movies(add_movie, 1)
    reserve(job)
    scores = {"imdb_rating": 7.9, "metacritic": 81, "languages": ["Korean", "English"]}
    assert job.put("/omdb/scores/1", json=scores).status_code == 204
    movie = job.get("/movies/1").json()
    assert (movie["imdb_rating"], movie["metacritic"]) == (7.9, 81)
    assert movie["imdb_languages"] == ["Korean", "English"]
    clock["now"] += timedelta(days=30)
    assert reserve(job)[0] == []


def test_a_movie_omdb_does_not_have_is_not_offered_again(job, add_movie, clock):
    add_movies(add_movie, 1)
    reserve(job)
    assert job.put("/omdb/scores/1", json={"languages": []}).status_code == 204
    clock["now"] += timedelta(days=30)
    assert reserve(job)[0] == []


def test_scores_for_an_unknown_movie_are_a_problem(job):
    response = job.put("/omdb/scores/1", json={})
    assert response.json()["type"] == "urn:moviepilot:problem:movie_not_found"


def stored_languages(app, tmdb_id):
    with Session(app.state.engine) as session:
        movie = session.get(Movie, tmdb_id)
        return movie.imdb_languages, movie.main_language


def test_a_movie_fetched_before_languages_were_kept_is_offered_again_once(job, add_movie, clock):
    fetched = {"omdb_attempted_at": NOON, "omdb_fetched_at": NOON - timedelta(days=9)}
    add_movie(1, imdb_id="tt1", tmdb_votes=300, **fetched)
    add_movie(2, imdb_id="tt2", tmdb_votes=200, imdb_languages=[], **fetched)
    add_movie(3, imdb_id="tt3", tmdb_votes=100)
    add_movie(4, imdb_id="tt4", tmdb_votes=50, imdb_languages=["French"], **fetched)
    assert reserve(job) == ([3], 979)
    job.put("/omdb/scores/3", json={"languages": []})
    clock["now"] += timedelta(hours=1)
    assert reserve(job) == ([1], 978)
    job.put("/omdb/scores/1", json={"imdb_rating": 8.0, "languages": ["English"]})
    clock["now"] += timedelta(days=1)
    assert reserve(job)[0] == []


@pytest.mark.parametrize(
    ("names", "main"),
    [
        (["Korean", "English"], "ko"),
        (["Mandarin", "English"], "zh"),
        (["Klingon", "English"], None),
        ([], None),
    ],
)
def test_the_main_language_is_the_first_imdb_language(job, app, add_movie, names, main):
    add_movies(add_movie, 1)
    job.put("/omdb/scores/1", json={"languages": names})
    assert stored_languages(app, 1) == (names, main)


def test_an_old_job_that_sends_no_languages_leaves_them_alone(job, app, add_movie):
    add_movie(1, imdb_id="tt1", imdb_languages=["French"], main_language="fr")
    assert job.put("/omdb/scores/1", json={"imdb_rating": 7.0}).status_code == 204
    assert stored_languages(app, 1) == (["French"], "fr")


@pytest.mark.parametrize(
    "languages", [[f"Language {n}" for n in range(21)], ["x" * 41], [""], "English"]
)
def test_languages_catalog_cannot_hold_are_rejected(job, add_movie, languages):
    add_movies(add_movie, 1)
    assert job.put("/omdb/scores/1", json={"languages": languages}).status_code == 422
