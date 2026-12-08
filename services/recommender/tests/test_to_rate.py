import numpy as np
import pytest

from recommender.mf import Model
from recommender.models import DIMENSIONS


def axis(index: int, other: int | None = None, weight: float = 0.0) -> np.ndarray:
    """A vector of length 1 along one axis, optionally leaning towards a second axis."""
    vector = np.zeros(DIMENSIONS, dtype=np.float32)
    vector[index] = 1
    if other is not None:
        vector[other] = weight
    return vector / np.linalg.norm(vector)


def assert_problem(response, status, code):
    assert response.status_code == status, response.text
    assert response.json()["type"] == f"urn:moviepilot:problem:{code}"


DANA = 1
# Ids in order of popularity. 1 and 2 are nearly the same movie, as are 3 and 4.
MOVIES = {
    1: axis(0, 9, 0.1),
    2: axis(0, 8, 0.1),
    3: axis(1, 9, 0.1),
    4: axis(1, 8, 0.1),
    5: axis(2),
    6: axis(3),
} | {i: axis(i) for i in range(7, 13)}


@pytest.fixture
def catalog(add_movies):
    add_movies(MOVIES)


def to_rate(client, limit=None) -> list[int]:
    query = f"?limit={limit}" if limit else ""
    response = client.get(f"/recommendations/{DANA}/to-rate{query}")
    assert response.status_code == 200, response.text
    return [item["tmdb_id"] for item in response.json()["items"]]


def test_a_new_user_gets_well_known_movies_that_differ(catalog, as_user):
    assert to_rate(as_user(DANA), limit=3) == [1, 3, 5]


def test_answered_movies_and_their_look_alikes_wait(catalog, as_user, users_ratings):
    users_ratings.answers = {
        "ratings": [{"tmdb_id": 1, "stars": 4, "updated_at": "2026-12-06T10:00:00Z"}],
        "watchlist": [],
        "not_seen": [{"tmdb_id": 3, "answered_at": "2026-12-06T10:00:00Z"}],
    }
    picks = to_rate(as_user(DANA), limit=4)
    assert picks[:2] == [5, 6]
    assert not {1, 3} & set(picks)


def test_watchlist_movies_are_not_asked_about(catalog, as_user, users_ratings):
    users_ratings.answers["watchlist"] = [{"tmdb_id": 1, "added_at": "2026-12-06T10:00:00Z"}]
    assert 1 not in to_rate(as_user(DANA), limit=20)


def test_when_everything_is_answered_the_feed_is_empty(catalog, as_user, users_ratings):
    users_ratings.answers["not_seen"] = [
        {"tmdb_id": m, "answered_at": "2026-12-06T10:00:00Z"} for m in MOVIES
    ]
    assert to_rate(as_user(DANA)) == []


def test_the_answers_are_read_with_the_users_own_session(catalog, as_user, users_ratings):
    to_rate(as_user(DANA))
    assert users_ratings.cookies[0].startswith("session=")


def test_users_ratings_down_is_a_503(catalog, as_user, users_ratings):
    users_ratings.down = True
    response = as_user(DANA).get(f"/recommendations/{DANA}/to-rate")
    assert_problem(response, 503, "users_ratings_unavailable")


@pytest.mark.parametrize("limit", [0, 21])
def test_limit_is_1_to_20(catalog, as_user, limit):
    response = as_user(DANA).get(f"/recommendations/{DANA}/to-rate?limit={limit}")
    assert_problem(response, 422, "validation_error")


def test_the_pool_reaches_past_the_most_popular_movies(add_movies, as_user, users_ratings):
    """With the 1,000 most popular answered, the next ones still come."""
    from recommender import recommendations

    vectors = {i: axis(i % 1000, (i + 1) % 1000, 0.5) for i in range(1, 1006)}
    add_movies(vectors)
    users_ratings.answers["not_seen"] = [
        {"tmdb_id": m, "answered_at": "2026-12-06T10:00:00Z"} for m in range(1, 1001)
    ]
    assert recommendations.POOL_SIZE == 1000
    picks = to_rate(as_user(DANA), limit=5)
    assert sorted(picks) == list(range(1001, 1006))
    assert np.all(np.array(picks) > 1000)


def people_model() -> Model:
    """What MovieLens users' ratings say about MOVIES: the people who like 1 like 6, and the
    people who like 3 like 2. Nothing is known about the rest."""
    ids = sorted(MOVIES)
    factors = np.zeros((len(ids), 2), dtype=np.float32)
    for movie, kind in {1: 0, 6: 0, 3: 1, 2: 1}.items():
        factors[ids.index(movie), kind] = 1
    return Model(
        tmdb_ids=np.array(ids, dtype=np.int64),
        factors=factors,
        biases=np.zeros(len(ids), dtype=np.float32),
        rating_counts=np.full(len(ids), 1000, dtype=np.int64),
        average=3.5,
        regularization=0.05,
        version="test-feed",
    )


def rated_1_and_3(users_ratings, recompute):
    users_ratings.answers["ratings"] = [
        {"tmdb_id": m, "stars": s, "updated_at": "2026-12-06T10:00:00Z"}
        for m, s in {1: 5, 3: 2}.items()
    ]
    recompute(DANA, {1: 5, 3: 2})


def test_with_the_model_the_feed_asks_first_what_the_user_likely_loves(
    catalog, as_user, users_ratings, recompute, use_model
):
    rated_1_and_3(users_ratings, recompute)  # Loved 1, disliked 3.
    use_model(people_model())
    # 6 first: people who like 1 like it, so the user has likely seen it. 2 is the most popular,
    # but people who like 3 like it: it drops below 4 and 5, which the model knows nothing about.
    assert to_rate(as_user(DANA), limit=4) == [6, 4, 5, 2]


def test_without_the_model_the_feed_goes_by_the_movie_text(
    catalog, as_user, users_ratings, recompute
):
    rated_1_and_3(users_ratings, recompute)
    assert to_rate(as_user(DANA), limit=2) == [5, 6]
