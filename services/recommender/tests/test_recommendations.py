from datetime import UTC, datetime, timedelta

import numpy as np
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from recommender.models import DIMENSIONS, MovieVector, TasteProfile
from recommender.taste import predicted_stars


def axis(index: int, other: int | None = None, weight: float = 0.0) -> np.ndarray:
    """A vector of length 1 along one axis, optionally leaning towards a second axis."""
    vector = np.zeros(DIMENSIONS, dtype=np.float32)
    vector[index] = 1
    if other is not None:
        vector[other] = weight
    return vector / np.linalg.norm(vector)


DANA, LEE = 1, 2
# Three kinds of movie. Each leans a little towards its own axis, so no two are the same.
SCIFI = {100 + i: axis(0, 10 + i, 0.4) for i in range(12)}
ROMANCE = {200 + i: axis(1, 30 + i, 0.4) for i in range(12)}
HORROR = {300 + i: axis(2, 50 + i, 0.4) for i in range(12)}
UNKNOWN = 999


def assert_problem(response, status, code):
    assert response.status_code == status, response.text
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["type"] == f"urn:moviepilot:problem:{code}"


@pytest.fixture
def catalog(add_movies):
    add_movies(SCIFI | ROMANCE | HORROR)


def loves_scifi_hates_horror() -> dict[int, int]:
    """Ten ratings: 6 science fiction movies 5 stars, 4 horror movies 1 star."""
    return {m: 5 for m in list(SCIFI)[:6]} | {m: 1 for m in list(HORROR)[:4]}


def test_recompute_needs_the_internal_secret(app, catalog):
    body = {"ratings": [{"tmdb_id": 100, "stars": 5}]}
    for headers in [{}, {"Authorization": "Bearer wrong"}]:
        response = TestClient(app).post(f"/profiles/{DANA}/recompute", json=body, headers=headers)
        assert_problem(response, 401, "unauthorized")


@pytest.mark.parametrize("stars", [0, 6, "5"])
def test_recompute_checks_the_stars(internal, stars):
    body = {"ratings": [{"tmdb_id": 100, "stars": stars}]}
    response = internal.post(f"/profiles/{DANA}/recompute", json=body)
    assert_problem(response, 422, "validation_error")


def test_under_ten_ratings_there_is_no_list_and_no_match(catalog, recompute, as_user):
    recompute(DANA, {m: 5 for m in list(SCIFI)[:9]})
    dana = as_user(DANA)
    response = dana.get(f"/recommendations/{DANA}")
    assert_problem(response, 409, "need_more_ratings")
    assert "1 more" in response.json()["detail"]
    assert_problem(dana.get(f"/recommendations/{DANA}/movies/200"), 409, "need_more_ratings")


def test_no_ratings_yet_is_the_same_as_too_few(catalog, as_user):
    assert_problem(as_user(DANA).get(f"/recommendations/{DANA}"), 409, "need_more_ratings")


def test_the_list_puts_what_the_user_likes_first_and_leaves_out_rated_movies(
    catalog, recompute, as_user
):
    ratings = loves_scifi_hates_horror()
    recompute(DANA, ratings)
    body = as_user(DANA).get(f"/recommendations/{DANA}?limit=100").json()
    ids = [item["tmdb_id"] for item in body["items"]]
    assert not set(ids) & set(ratings)
    assert len(ids) == 36 - 10
    # The 6 science fiction movies not rated come first, horror last.
    assert set(ids[:6]) == set(SCIFI) - set(ratings)
    assert set(ids[-8:]) == set(HORROR) - set(ratings)
    matches = [item["match_pct"] for item in body["items"]]
    assert matches == sorted(matches, reverse=True)
    assert all(1 <= m <= 99 for m in matches)
    assert body["rating_count"] == 10
    assert body["model_version"] == "v1-content"


def test_the_list_is_limited(catalog, recompute, as_user):
    recompute(DANA, loves_scifi_hates_horror())
    body = as_user(DANA).get(f"/recommendations/{DANA}?limit=3").json()
    assert len(body["items"]) == 3


def test_any_movie_has_a_match_rated_or_not(catalog, recompute, as_user):
    ratings = loves_scifi_hates_horror()
    recompute(DANA, ratings)
    dana = as_user(DANA)
    liked = dana.get(f"/recommendations/{DANA}/movies/100").json()
    disliked = dana.get(f"/recommendations/{DANA}/movies/300").json()
    unseen_scifi = dana.get(f"/recommendations/{DANA}/movies/111").json()
    assert liked["tmdb_id"] == 100
    assert liked["match_pct"] > 80 > 20 > disliked["match_pct"]
    # The 12 science fiction movies take the top third of 36: 68 % or more.
    assert unseen_scifi["match_pct"] >= 68


def test_a_movie_without_an_embedding_has_no_match(catalog, recompute, as_user):
    recompute(DANA, loves_scifi_hates_horror())
    response = as_user(DANA).get(f"/recommendations/{DANA}/movies/{UNKNOWN}")
    assert_problem(response, 404, "movie_not_found")


def test_a_new_rating_changes_the_list(catalog, recompute, as_user):
    recompute(DANA, loves_scifi_hates_horror())
    dana = as_user(DANA)
    before = dana.get(f"/recommendations/{DANA}/movies/211").json()["match_pct"]
    # More romance at 5 stars than science fiction: romance moves to the top.
    recompute(DANA, loves_scifi_hates_horror() | {m: 5 for m in list(ROMANCE)[:7]})
    after = dana.get(f"/recommendations/{DANA}/movies/211").json()["match_pct"]
    # Of 36 movies, the 12 romance ones were in the middle third and now take the top third.
    assert before < 67 < after


def test_removing_ratings_below_ten_closes_the_list_again(catalog, recompute, as_user):
    ratings = loves_scifi_hates_horror()
    recompute(DANA, ratings)
    recompute(DANA, dict(list(ratings.items())[:9]))
    assert_problem(as_user(DANA).get(f"/recommendations/{DANA}"), 409, "need_more_ratings")


def test_ratings_of_movies_without_embeddings_count_but_do_not_shape_the_profile(
    catalog, recompute, as_user
):
    recompute(DANA, loves_scifi_hates_horror() | {UNKNOWN: 5})
    body = as_user(DANA).get(f"/recommendations/{DANA}").json()
    assert body["rating_count"] == 11
    assert body["items"][0]["tmdb_id"] in SCIFI


def test_users_have_their_own_lists(catalog, recompute, as_user):
    recompute(DANA, loves_scifi_hates_horror())
    recompute(LEE, {m: 5 for m in list(ROMANCE)[:10]})
    top = as_user(LEE).get(f"/recommendations/{LEE}").json()["items"][0]["tmdb_id"]
    assert top in ROMANCE


def test_a_list_needs_a_session(app, catalog, make_token):
    assert_problem(TestClient(app).get(f"/recommendations/{DANA}"), 401, "not_signed_in")
    for cookie in [
        "nonsense",
        make_token(DANA, secret="another-secret-that-is-32-bytes-long"),
        make_token(DANA, iss="someone-else"),
    ]:
        client = TestClient(app, cookies={"session": cookie})
        assert_problem(client.get(f"/recommendations/{DANA}"), 401, "not_signed_in")


@pytest.mark.parametrize("path", ["", "/movies/100", "/to-rate"])
def test_nobody_sees_another_users_recommendations(catalog, recompute, as_user, path):
    recompute(DANA, loves_scifi_hates_horror())
    assert_problem(as_user(LEE).get(f"/recommendations/{DANA}{path}"), 403, "not_your_profile")


def test_before_the_embed_job_has_run(recompute, as_user):
    recompute(DANA, loves_scifi_hates_horror())  # Still accepted, so ratings are not lost.
    dana = as_user(DANA)
    for path in ["", "/movies/100", "/to-rate"]:
        assert_problem(dana.get(f"/recommendations/{DANA}{path}"), 503, "embeddings_missing")


def test_the_list_goes_from_the_best_predicted_rating_down(
    engine, add_movies, recompute, as_user
):
    rng = np.random.default_rng(0)
    vectors = {}
    for tmdb_id in range(1000, 1300):
        vector = np.zeros(DIMENSIONS, dtype=np.float32)
        vector[:20] = rng.normal(size=20)
        vectors[tmdb_id] = vector / np.linalg.norm(vector)
    add_movies(vectors)
    ratings = {m: 5 for m in range(1000, 1005)} | {m: 1 for m in range(1005, 1010)}
    recompute(DANA, ratings)

    with Session(engine) as session:
        rows = session.execute(
            select(MovieVector.tmdb_id, MovieVector.centered).order_by(MovieVector.tmdb_id)
        ).all()
    ids = [tmdb_id for tmdb_id, _ in rows]
    matrix = np.stack([centered for _, centered in rows])
    rated = [ids.index(m) for m in ratings]
    predicted = predicted_stars(matrix @ matrix[rated].T, np.array(list(ratings.values())))
    unrated = [i for i in range(len(ids)) if ids[i] not in ratings]
    expected = [ids[i] for i in sorted(unrated, key=lambda i: -predicted[i])][:100]

    body = as_user(DANA).get(f"/recommendations/{DANA}?limit=100").json()
    assert [item["tmdb_id"] for item in body["items"]] == expected
    matches = [item["match_pct"] for item in body["items"]]
    assert matches == sorted(matches, reverse=True)
    assert matches[0] - matches[-1] > 10  # Not all 98 and 99 any more.


def stored_ratings(engine, user_id: int) -> dict[str, int]:
    with Session(engine) as session:
        return session.get(TasteProfile, user_id).ratings


def test_an_older_recompute_that_arrives_late_changes_nothing(engine, catalog, recompute):
    now = datetime.now(UTC)
    recompute(DANA, {100: 5, 200: 1}, as_of=now)
    recompute(DANA, {100: 5}, as_of=now - timedelta(seconds=1))
    assert stored_ratings(engine, DANA) == {"100": 5, "200": 1}
    recompute(DANA, {100: 4}, as_of=now + timedelta(seconds=1))
    assert stored_ratings(engine, DANA) == {"100": 4}


def test_recompute_needs_to_know_when_the_ratings_were_read(internal):
    body = {"ratings": [{"tmdb_id": 100, "stars": 5}]}
    assert_problem(internal.post(f"/profiles/{DANA}/recompute", json=body), 422, "validation_error")


def test_ratings_without_embeddings_give_no_list_yet(catalog, recompute, as_user):
    # E.g. an embed run that stopped before reaching the user's movies.
    recompute(DANA, {5000 + i: 5 for i in range(10)})
    dana = as_user(DANA)
    assert_problem(dana.get(f"/recommendations/{DANA}"), 503, "profile_not_ready")
    assert_problem(dana.get(f"/recommendations/{DANA}/movies/100"), 503, "profile_not_ready")
