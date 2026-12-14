from datetime import UTC, datetime, timedelta

import numpy as np
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from recommender.main import _start_up
from recommender.models import DIMENSIONS, MovieVector, Recommendation, TasteProfile
from recommender.profiles import _predict
from recommender.taste import predicted_stars, taste_vector
from recommender.vectors import recenter, save_embedding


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
    assert liked["tmdb_id"] == 100
    assert liked["method"] == "predicted"
    assert liked["match_pct"] > 80 > 20 > disliked["match_pct"]
    unseen_scifi = dana.get(f"/recommendations/{DANA}/movies/111?method=similarity").json()
    assert unseen_scifi["method"] == "similarity"
    # The 12 science fiction movies take the top third of 36: 68 % or more.
    assert unseen_scifi["match_pct"] >= 68


def test_a_movie_without_an_embedding_has_no_match(catalog, recompute, as_user):
    recompute(DANA, loves_scifi_hates_horror())
    response = as_user(DANA).get(f"/recommendations/{DANA}/movies/{UNKNOWN}")
    assert_problem(response, 404, "movie_not_found")


def test_a_new_rating_changes_the_list(catalog, recompute, as_user):
    recompute(DANA, loves_scifi_hates_horror())
    dana = as_user(DANA)
    path = f"/recommendations/{DANA}/movies/211?method=similarity"
    before = dana.get(path).json()["match_pct"]
    # More romance at 5 stars than science fiction: romance moves to the top.
    recompute(DANA, loves_scifi_hates_horror() | {m: 5 for m in list(ROMANCE)[:7]})
    after = dana.get(path).json()["match_pct"]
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


@pytest.fixture
def random_catalog(engine, add_movies, recompute):
    """300 movies pointing every which way, and Dana's 10 ratings of them. Returns the centered
    vectors as stored (ids in order, matrix) and the ratings."""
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
    return ids, np.stack([centered for _, centered in rows]), ratings


def best_unrated(ids, ratings, score) -> list[int]:
    unrated = [i for i in range(len(ids)) if ids[i] not in ratings]
    return [ids[i] for i in sorted(unrated, key=lambda i: -score[i])][:100]


def test_the_list_goes_from_the_best_predicted_rating_down(random_catalog, as_user):
    ids, matrix, ratings = random_catalog
    rated = [ids.index(m) for m in ratings]
    predicted = predicted_stars(matrix @ matrix[rated].T, np.array(list(ratings.values())))

    body = as_user(DANA).get(f"/recommendations/{DANA}?limit=100").json()
    assert body["method"] == "predicted"
    assert [item["tmdb_id"] for item in body["items"]] == best_unrated(ids, ratings, predicted)
    matches = [item["match_pct"] for item in body["items"]]
    assert matches == sorted(matches, reverse=True)
    assert matches[0] - matches[-1] > 10  # Not all 98 and 99 any more.


def test_the_similarity_list_goes_from_the_most_like_the_profile_down(random_catalog, as_user):
    ids, matrix, ratings = random_catalog
    profile = taste_vector([(matrix[ids.index(m)], s) for m, s in ratings.items()])

    body = as_user(DANA).get(f"/recommendations/{DANA}?limit=100&method=similarity").json()
    assert body["method"] == "similarity"
    assert {item["method"] for item in body["items"]} == {"similarity"}
    expected = best_unrated(ids, ratings, matrix @ profile)
    assert [item["tmdb_id"] for item in body["items"]] == expected
    matches = [item["match_pct"] for item in body["items"]]
    assert matches == sorted(matches, reverse=True)
    # A rank in the catalog: the best 100 of 300 are all in the top 40 %.
    assert matches[-1] >= 60


def test_each_method_has_its_own_list_and_match(random_catalog, as_user):
    dana = as_user(DANA)
    lists = {
        method: dana.get(f"/recommendations/{DANA}?limit=5&method={method}").json()["items"]
        for method in ["predicted", "similarity"]
    }
    assert lists["predicted"] != lists["similarity"]
    for method, items in lists.items():
        top = items[0]["tmdb_id"]
        match = dana.get(f"/recommendations/{DANA}/movies/{top}?method={method}").json()
        assert match == items[0]


@pytest.mark.parametrize("path", ["", "/movies/100"])
def test_an_unknown_method_is_refused(catalog, recompute, as_user, path):
    recompute(DANA, loves_scifi_hates_horror())
    response = as_user(DANA).get(f"/recommendations/{DANA}{path}?method=v3")
    assert_problem(response, 422, "validation_error")


def methods_stored(engine, user_id: int) -> set[str]:
    with Session(engine) as session:
        return set(
            session.scalars(
                select(func.distinct(Recommendation.method)).where(
                    Recommendation.user_id == user_id
                )
            )
        )


def forget_predicted_list(engine, user_id: int) -> None:
    """As stored before the "predicted" method existed."""
    with Session(engine) as session:
        session.execute(
            delete(Recommendation).where(
                Recommendation.user_id == user_id, Recommendation.method == "predicted"
            )
        )
        session.commit()


def test_a_missing_list_is_not_ready_rather_than_empty(engine, catalog, recompute, as_user):
    recompute(DANA, loves_scifi_hates_horror())
    forget_predicted_list(engine, DANA)
    dana = as_user(DANA)
    assert_problem(dana.get(f"/recommendations/{DANA}"), 503, "profile_not_ready")
    assert_problem(dana.get(f"/recommendations/{DANA}/movies/200"), 503, "profile_not_ready")
    # The other method's list is still there.
    assert dana.get(f"/recommendations/{DANA}?method=similarity").json()["items"]


def test_lists_missing_a_method_are_rebuilt_at_start(engine, catalog, recompute, caplog):
    recompute(DANA, loves_scifi_hates_horror())
    recompute(LEE, loves_scifi_hates_horror())
    forget_predicted_list(engine, DANA)
    caplog.set_level("INFO", logger="recommender.main")
    _start_up(engine)
    assert methods_stored(engine, DANA) == {"predicted", "similarity"}
    assert "rebuilt 1 lists" in caplog.text  # Lee's lists were complete.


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


def test_a_recompute_uses_what_the_embed_job_changed(engine, catalog, recompute, as_user):
    """The recompute keeps the movie vectors in memory; a new embedding, or a removed movie,
    must still reach the next list."""
    ratings = loves_scifi_hates_horror()
    recompute(DANA, ratings)
    dana = as_user(DANA)
    path = f"/recommendations/{DANA}/movies/211"
    before = dana.get(path).json()["match_pct"]

    # The movie's text changed and it is embedded again, now like the liked science fiction.
    with Session(engine) as session:
        save_embedding(session, 211, 24, "hash-211-new", SCIFI[100].tolist())
        recenter(session)
        session.commit()
    recompute(DANA, ratings)
    assert dana.get(path).json()["match_pct"] > before

    # The movie left the catalog.
    with Session(engine) as session:
        session.execute(delete(MovieVector).where(MovieVector.tmdb_id == 211))
        recenter(session)
        session.commit()
    recompute(DANA, ratings)
    assert_problem(dana.get(path), 404, "movie_not_found")


def test_predictions_in_chunks_are_the_same_as_all_at_once(random_catalog, monkeypatch):
    ids, matrix, ratings = random_catalog
    rows = np.array([ids.index(m) for m in ratings])
    stars = np.array(list(ratings.values()))
    whole = matrix @ matrix[rows].T
    whole[rows, np.arange(len(rows))] = 0
    monkeypatch.setattr("recommender.profiles.CHUNK", 7)  # Rated movies fall in several chunks.
    np.testing.assert_allclose(_predict(matrix, rows, stars), predicted_stars(whole, stars))


# GET /recommendations/{user}/movies/{tmdb_id}/neighbours: the rated movies most like a movie,
# which the ai service grounds "Why you'll like it" in.

LIKED_SCIFI = list(SCIFI)[:6]
HATED_HORROR = list(HORROR)[:4]


@pytest.fixture
def dana_rated(catalog, recompute, as_user):
    recompute(DANA, loves_scifi_hates_horror())
    return as_user(DANA)


def neighbours(client, tmdb_id: int, **params):
    response = client.get(f"/recommendations/{DANA}/movies/{tmdb_id}/neighbours", params=params)
    assert response.status_code == 200, response.text
    return response.json()


def test_a_movie_like_the_liked_ones_gets_liked_neighbours_most_alike_first(dana_rated):
    body = neighbours(dana_rated, list(SCIFI)[8])
    items = body["items"]
    assert body["tmdb_id"] == list(SCIFI)[8]
    assert len(items) == 3
    assert {item["tmdb_id"] for item in items} <= set(LIKED_SCIFI)
    assert all(item["stars"] == 5 for item in items)
    similarities = [item["similarity"] for item in items]
    assert similarities == sorted(similarities, reverse=True)


def test_a_disliked_movie_closer_than_the_liked_ones_is_added(dana_rated):
    items = neighbours(dana_rated, list(HORROR)[8])["items"]
    liked = [item for item in items if item["stars"] >= 4]
    disliked = [item for item in items if item["stars"] <= 2]
    assert len(liked) == 3
    assert len(disliked) == 1
    assert disliked[0]["tmdb_id"] in HATED_HORROR
    assert disliked[0]["similarity"] > min(item["similarity"] for item in liked)


def test_a_disliked_movie_less_alike_than_the_liked_ones_is_left_out(dana_rated):
    items = neighbours(dana_rated, list(SCIFI)[8])["items"]
    assert all(item["stars"] >= 4 for item in items)


def test_limit_sets_how_many_liked_movies(dana_rated):
    assert len(neighbours(dana_rated, list(SCIFI)[8], limit=1)["items"]) == 1


def test_a_rated_movie_is_not_its_own_neighbour(dana_rated):
    rated = LIKED_SCIFI[0]
    assert rated not in {item["tmdb_id"] for item in neighbours(dana_rated, rated)["items"]}


def test_with_nothing_liked_the_nearest_of_any_rating_are_given(catalog, recompute, as_user):
    recompute(DANA, {m: 3 for m in LIKED_SCIFI} | {m: 2 for m in HATED_HORROR})
    items = neighbours(as_user(DANA), list(SCIFI)[8])["items"]
    assert len(items) == 3
    assert {item["tmdb_id"] for item in items} <= set(LIKED_SCIFI)


def test_a_movie_without_an_embedding_is_not_found(dana_rated):
    response = dana_rated.get(f"/recommendations/{DANA}/movies/{UNKNOWN}/neighbours")
    assert_problem(response, 404, "movie_not_found")


def test_under_ten_ratings_there_are_no_neighbours(catalog, recompute, as_user):
    recompute(DANA, {m: 5 for m in LIKED_SCIFI})
    response = as_user(DANA).get(f"/recommendations/{DANA}/movies/{list(ROMANCE)[0]}/neighbours")
    assert_problem(response, 409, "need_more_ratings")


def test_only_the_signed_in_user_may_ask(dana_rated, as_user, app):
    path = f"/recommendations/{DANA}/movies/{list(SCIFI)[8]}/neighbours"
    assert_problem(as_user(LEE).get(path), 403, "not_your_profile")
    assert_problem(TestClient(app).get(path), 401, "not_signed_in")


def rank(client, body: dict, query: str = ""):
    return client.post(f"/recommendations/{DANA}/rank{query}", json=body)


def test_rank_orders_only_the_given_movies_by_match_and_leaves_out_rated_ones(
    catalog, recompute, as_user
):
    ratings = loves_scifi_hates_horror()
    recompute(DANA, ratings)
    given = list(HORROR) + [list(SCIFI)[-1], UNKNOWN]
    response = rank(as_user(DANA), {"ids": given, "limit": 5})
    assert response.status_code == 200, response.text
    body = response.json()
    ids = [item["tmdb_id"] for item in body["items"]]
    assert len(ids) == 5
    assert ids[0] == list(SCIFI)[-1]  # The one movie of the kind she loves.
    assert set(ids[1:]) <= set(HORROR) - set(ratings)
    matches = [item["match_pct"] for item in body["items"]]
    assert matches == sorted(matches, reverse=True)
    assert body["method"] == "predicted"
    assert all(item["similarity"] is None for item in body["items"])
    assert all(item["based_on"] == [] for item in body["items"])


def test_rank_based_on_gives_each_movie_the_same_rated_movies_as_neighbours(
    catalog, recompute, as_user
):
    recompute(DANA, loves_scifi_hates_horror())
    client = as_user(DANA)
    body = rank(client, {"ids": list(SCIFI) + list(HORROR), "limit": 6, "based_on": 3}).json()
    assert len(body["items"]) == 6
    for item in body["items"]:
        assert item["based_on"] == neighbours(client, item["tmdb_id"])["items"]


def test_rank_like_keeps_the_movies_most_like_those_then_orders_them_by_match(
    catalog, recompute, as_user, monkeypatch
):
    monkeypatch.setattr("recommender.recommendations.LIKE_POOL", 4)
    recompute(DANA, loves_scifi_hates_horror())
    seed = list(ROMANCE)[5]
    body = rank(
        as_user(DANA), {"ids": list(ROMANCE) + list(HORROR), "like": [seed], "limit": 10}
    ).json()
    ids = [item["tmdb_id"] for item in body["items"]]
    assert len(ids) == 4
    assert set(ids) <= set(ROMANCE) - {seed}
    assert all(item["similarity"] > 0.5 for item in body["items"])
    matches = [item["match_pct"] for item in body["items"]]
    assert matches == sorted(matches, reverse=True)


def test_rank_can_use_another_method(catalog, recompute, as_user):
    recompute(DANA, loves_scifi_hates_horror())
    body = rank(as_user(DANA), {"ids": list(ROMANCE)}, "?method=similarity").json()
    assert body["method"] == "similarity"


def test_rank_like_without_an_embedding_is_a_problem(catalog, recompute, as_user):
    recompute(DANA, loves_scifi_hates_horror())
    response = rank(as_user(DANA), {"ids": list(ROMANCE), "like": [UNKNOWN]})
    assert_problem(response, 404, "movie_not_found")


def test_rank_needs_ten_ratings_and_the_users_own_session(catalog, recompute, as_user, app):
    recompute(DANA, {m: 5 for m in list(SCIFI)[:9]})
    assert_problem(rank(as_user(DANA), {"ids": [200]}), 409, "need_more_ratings")
    assert_problem(rank(as_user(LEE), {"ids": [200]}), 403, "not_your_profile")
    assert_problem(rank(TestClient(app), {"ids": [200]}), 401, "not_signed_in")


@pytest.mark.parametrize(
    "body",
    [
        {"ids": []},
        {"ids": [0]},
        {"ids": [1], "like": [1, 2, 3, 4]},
        {"ids": [1], "limit": 31},
        {"ids": [1], "based_on": 6},
    ],
)
def test_rank_checks_its_body(catalog, recompute, as_user, body):
    recompute(DANA, loves_scifi_hates_horror())
    assert_problem(rank(as_user(DANA), body), 422, "validation_error")
